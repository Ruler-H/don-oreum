"""혜택 탐색 에이전트 테스트. Gemini 와 벡터 검색은 mock 한다."""

from datetime import date
from unittest.mock import MagicMock, patch

import pytest

from agents import benefits, policy_rules
from agents.llm import LLMError
from agents.schemas import (
    BenefitInput,
    BenefitType,
    Eligibility,
    PolicyDoc,
    PolicyRequirements,
    UserProfile,
)

EUNBYEOL = UserProfile(
    user_id="u002",
    nickname="은별",
    age=29,
    region="서귀포시 동홍동",
    job="호텔 프런트 (교대 근무)",
    employment_type="정규직",
    monthly_net_income=2_150_000,
    pay_day=10,
    housing_type="행복주택",
    monthly_rent=220_000,
    has_car=True,
)
INPUT = BenefitInput(profile=EUNBYEOL, query="2년 뒤 전세 보증금 마련")


def doc(pid, name, distance=0.2, min_age=None, max_age=None, scope="jeju", url=None):
    return PolicyDoc(
        policy_id=pid,
        name=name,
        scope=scope,
        category="주거",
        subcategory="전월세 및 주거급여 지원",
        supervising_org="제주특별자치도",
        min_age=min_age,
        max_age=max_age,
        support="월 20만 원",
        apply_url=url,
        biz_end=date(2026, 12, 31),
        distance=distance,
    )


def req(**kw):
    return PolicyRequirements(**{"benefit_type": BenefitType.HOUSING, **kw})


def with_req(d, **kw):
    return d.model_copy(update={"requirements": req(**kw)})


def test_쿼리는_프로필_목표_자산형성_세_가지():
    profile_q, goal_q, asset_q = benefits.search_queries(INPUT)

    assert "서귀포시" in profile_q and "29세" in profile_q and "행복주택" in profile_q
    assert "215만 원" in profile_q  # 소득은 읽기 쉬운 금액으로
    assert "전세 보증금" in goal_q
    assert asset_q == benefits.ASSET_QUERY


def test_쿼리별_결과를_순위대로_번갈아_합치고_같은_이름은_하나만():
    a = [doc("a1", "전국 대출", 0.1), doc("a2", "전국 보증", 0.11)]
    b = [doc("b1", "제주 재형저축", 0.3), doc("b2", "전국  대출", 0.12)]  # 공백만 다른 같은 이름

    merged = benefits.merge(a, b)

    assert [d.policy_id for d in merged] == ["a1", "b1", "a2"]


def test_미리_구조화한_조건을_코드로_판정하고_Gemini_를_부르지_않는다():
    docs = [
        with_req(doc("p1", "청년월세 지원"), monthly_value=200_000, homeless=True),
        doc("p2", "희망충전 월세", min_age=35, max_age=39),
        with_req(doc("p3", "신혼부부 전세 이자"), marital="married_or_parent"),
    ]
    profile = EUNBYEOL.model_copy(update={"marital_status": "미혼"})
    llm = MagicMock()
    with patch.object(policy_rules, "generate_json", llm):
        result = benefits.judge(INPUT.model_copy(update={"profile": profile}), docs, query="q")

    llm.assert_not_called()
    by_id = {b.benefit_id: b for b in result.benefits}
    assert by_id["p1"].eligibility == Eligibility.ELIGIBLE
    assert by_id["p1"].estimated_monthly_value == 200_000
    assert by_id["p2"].unmet_conditions == ["나이 조건(만 35~39세) 밖"]
    assert by_id["p3"].eligibility == Eligibility.INELIGIBLE
    assert by_id["p3"].unmet_conditions == ["신혼부부·기혼·자녀 양육 가구 대상 (현재 미혼)"]
    assert result.ai_explained is True
    assert result.query == "q"


def test_같은_입력이면_여러_번_판정해도_결과가_같다():
    docs = [
        with_req(doc("p1", "3만원 주택"), marital="married_or_parent", public_rental="required"),
        with_req(doc("p2", "희망사다리"), employment="regular", other_conditions=["중소기업 재직"]),
    ]

    results = [benefits.judge(INPUT, docs).model_dump() for _ in range(5)]

    assert all(r == results[0] for r in results)


def test_구조화가_없는_정책만_그때_구조화한다():
    stored = with_req(doc("p1", "a"))
    fresh = doc("p2", "b")
    extracted = {"p2": req(other_conditions=["중소기업 재직"])}
    with patch.object(policy_rules, "extract", return_value=extracted) as extract:
        result = benefits.judge(INPUT, [stored, fresh])

    assert [d.policy_id for d in extract.call_args.args[0]] == ["p2"]
    by_id = {b.benefit_id: b for b in result.benefits}
    assert by_id["p2"].eligibility == Eligibility.NEEDS_CHECK
    assert by_id["p2"].unmet_conditions == ["중소기업 재직 확인 필요"]
    assert result.ai_explained is True


def test_받을_수_있음_확인_필요_해당_없음_순으로_정렬한다():
    docs = [
        with_req(doc("p1", "a"), employment="student"),
        with_req(doc("p2", "b"), monthly_value=100_000, other_conditions=["y"]),
        with_req(doc("p3", "c"), monthly_value=50_000),
    ]
    result = benefits.judge(INPUT, docs)

    assert [b.benefit_id for b in result.benefits] == ["p3", "p2", "p1"]
    assert result.benefits[0].unmet_conditions == []


def test_월_금액은_상한으로_자른다():
    [b] = benefits.judge(INPUT, [with_req(doc("p1", "a"), monthly_value=9_000_000)]).benefits

    assert b.estimated_monthly_value == benefits.MAX_MONTHLY_VALUE


def test_구조화에_실패하면_확인_필요로_둔다():
    with patch.object(policy_rules, "generate_json", side_effect=LLMError("down")):
        result = benefits.judge(INPUT, [doc("p1", "청년 전월세 대출보증")])

    assert result.ai_explained is False
    assert result.benefits[0].eligibility == Eligibility.NEEDS_CHECK
    assert result.benefits[0].unmet_conditions == ["자격 조건 확인 필요"]


@pytest.mark.parametrize(
    ("url", "expected"), [("https://www.jeju.go.kr/a", "https://www.jeju.go.kr/a"), ("없음", None)]
)
def test_신청_URL_이_이상하면_비운다(url, expected):
    with patch.object(policy_rules, "generate_json", side_effect=LLMError("x")):
        [b] = benefits.judge(INPUT, [doc("p1", "a", url=url)]).benefits

    assert (str(b.apply_url) if b.apply_url else None) == expected


def test_가구_소득_비율로_중위소득_조건을_판정한다():
    profile = INPUT.profile.model_copy(
        update={"household_size": 1, "monthly_net_income": 2_300_000}
    )
    inp = INPUT.model_copy(update={"profile": profile})

    [b] = benefits.judge(inp, [with_req(doc("p1", "a"), median_income_limit=60)]).benefits

    assert b.eligibility == Eligibility.INELIGIBLE
    assert b.unmet_conditions == ["가구 기준 중위소득 60% 이하 (현재 약 90%)"]


def test_신규_가입이_끝난_정책은_판정하지_않고_해당_없음과_이유를_보여_준다():
    closed = doc("20250618005400111001", "청년 자산형성 지원(청년도약계좌)")
    llm = MagicMock(side_effect=LLMError("x"))
    with patch.object(policy_rules, "generate_json", llm):
        [b] = benefits.judge(INPUT, [closed]).benefits

    llm.assert_not_called()
    assert b.eligibility == Eligibility.INELIGIBLE
    assert b.unmet_conditions == ["2025년 12월 31일 신규 가입 종료 (후속 상품: 청년미래적금)"]


def test_자격이_되어도_모집_기간이_지난_정책_적금은_신청_안내를_붙인다():
    future = with_req(doc("20260605005400113228", "청년미래적금", scope="national"))
    [closed] = benefits.judge(INPUT, [future], today=date(2026, 12, 2)).benefits
    [opened] = benefits.judge(INPUT, [future], today=date(2026, 10, 8)).benefits

    assert closed.eligibility == Eligibility.ELIGIBLE
    assert "3차 모집은 2027년" in (closed.application_note or "")
    assert opened.application_note is None


@pytest.mark.parametrize(
    ("names", "same"),
    [
        (["(국토부) 26년 청년월세 지원사업", "청년월세 지원", "청년월세 한시 특별지원"], True),
        (["청년내일저축계좌사업", "청년내일저축계좌 운영"], True),
        (["청년월세 지원", "제주 청년 희망충전 월세 지원"], False),
        (["청년전용 보증부 월세대출", "청년 전월세 대출보증"], False),
        (["청년미래적금", "청년 자산형성 지원(청년도약계좌)"], False),
    ],
)
def test_같은_사업의_연도별_기관별_공고는_같은_키(names, same):
    keys = {benefits.program_key(n) for n in names}
    assert (len(keys) == 1) is same


def test_같은_사업은_하나로_합치고_가장_최근_공고를_남긴다():
    old = doc("old", "청년월세 한시 특별지원").model_copy(update={"biz_end": date(2025, 12, 31)})
    new = doc("new", "(국토부) 26년 청년월세 지원사업").model_copy(
        update={"biz_end": date(2026, 12, 31)}
    )
    other = doc("jeju", "제주 청년 희망충전 월세 지원")
    saving_a, saving_b = doc("a", "청년내일저축계좌사업"), doc("b", "청년내일저축계좌 운영")

    merged = benefits.merge([old, other, saving_a], [new, saving_b])

    # 순위대로 번갈아: old(→new 로 바뀜), new, jeju, b(먼저 나옴), a(같은 사업이라 빠짐)
    assert [d.policy_id for d in merged] == ["new", "jeju", "b"]


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("청년 전월세 대출보증", BenefitType.LOAN),
        ("청년전용 보증부 월세대출", BenefitType.LOAN),
        ("청년 전세 보증금 이자 지원", BenefitType.HOUSING),  # 보증금 지원은 대출이 아니다
    ],
)
def test_대출_보증은_Gemini_분류와_상관없이_loan(name, expected):
    [b] = benefits.judge(INPUT, [with_req(doc("p1", name))]).benefits

    assert b.benefit_type == expected


def test_신청_URL_이_없으면_참고_사이트를_scheme_붙여_링크로():
    loan = with_req(doc("p1", "청년 전월세 대출보증")).model_copy(
        update={"ref_url": "www.hf.go.kr"}
    )
    [b] = benefits.judge(INPUT, [loan]).benefits

    assert str(b.apply_url) == "https://www.hf.go.kr/"


def test_가구_소득_비율의_근거와_가정을_한_줄로_남긴다():
    one = EUNBYEOL.model_copy(update={"household_size": 1})
    family = EUNBYEOL.model_copy(
        update={"household_size": 4, "household_income": 6_500_000, "housing_type": "본가 거주"}
    )
    unknown = EUNBYEOL.model_copy(update={"household_size": 4, "household_income": None})

    assert benefits.income_basis(one) == (
        "가구 소득 판정 기준: 1인 가구라 본인 실수령액 월 215만 원 ÷ 2026년 1인 기준 중위소득 "
        "256만 4,238원 = 약 84%. 실수령액 기준이라 실제 소득 인정액과 다를 수 있어요."
    )
    assert "본가 거주 4인 가구, 부모 소득을 합친 가구 월 소득 650만 원(가정)" in (
        benefits.income_basis(family) or ""
    )
    assert "= 약 100%" in (benefits.income_basis(family) or "")
    assert benefits.income_basis(unknown) is None
    with patch.object(policy_rules, "generate_json", side_effect=LLMError("x")):
        result = benefits.judge(INPUT.model_copy(update={"profile": family}), [doc("p1", "a")])
    assert result.income_basis == benefits.income_basis(family)


# ---------------------------------------------------------------------------
# 나이: 온통청년 나이 칸이 '제한 없음'이어도 원문·알려진 조건으로 거른다
# ---------------------------------------------------------------------------


def _text_doc(pid, name, support):
    return doc(pid, name).model_copy(update={"support": support})


@pytest.mark.parametrize(
    ("policy", "expected"),
    [
        (doc("p1", "희망충전 월세", min_age=19, max_age=39), (19, 39)),  # 나이 칸이 먼저
        (
            _text_doc("p2", "청년 전월세 대출보증", "만 19~34세 무주택 청년"),
            (19, 34),
        ),
        # 범위가 여럿이면 가장 넓게 (일반 19~34, 차상위 15~39)
        (
            _text_doc("p3", "청년내일저축계좌", "일반 만 19~34세, 차상위 이하 만 15~39세"),
            (15, 39),
        ),
        (_text_doc("p4", "아이돌봄", "자녀 만 0~5세 가구"), None),  # 아이 나이는 쓰지 않는다
        (doc("20240109005400100005", "청년전용 보증부 월세대출"), (19, 34)),  # 원문에 없음
        (doc("20260605005400113228", "청년미래적금"), (19, 34)),  # 원문에 없음
        (doc("p5", "제주 청년 월세"), None),
    ],
)
def test_나이_조건을_찾는_순서(policy, expected):
    assert benefits.age_range(policy) == expected


def test_만_35세는_나이_칸이_비어_있는_청년_대출도_해당_없음():
    docs = [
        _text_doc("p2", "청년 전월세 대출보증", "연소득 7천만원 이하인 만 19~34세 무주택 청년"),
        doc("20240109005400100005", "청년전용 보증부 월세대출"),
    ]
    profile = EUNBYEOL.model_copy(update={"age": 35})

    result = benefits.judge(INPUT.model_copy(update={"profile": profile}), docs)

    assert [(b.eligibility, b.unmet_conditions) for b in result.benefits] == [
        (Eligibility.INELIGIBLE, ["나이 조건(만 19~34세) 밖"]),
        (Eligibility.INELIGIBLE, ["나이 조건(만 19~34세) 밖"]),
    ]


def test_온통청년_정책은_정책번호로_상세_공고_링크를_붙인다():
    # 원본 신청 URL 이 기관 메인 페이지여도 상세 링크는 그 사업의 공고 (12/5)
    home = "https://www.jeju.go.kr/jejusupport/index.htm"
    pid = "20260421005400212786"
    with patch.object(policy_rules, "generate_json", side_effect=LLMError("x")):
        [b] = benefits.judge(INPUT, [doc(pid, "일하는 청년 보금자리 지원 사업", url=home)]).benefits

    assert str(b.apply_url) == home
    assert str(b.detail_url) == benefits.YOUTHCENTER_DETAIL.format(pid)


def test_정책번호가_아니면_상세_링크를_만들지_않는다():
    assert benefits.detail_url("p1") is None
    assert benefits.detail_url("2026042100540021278") is None  # 19자리


def test_정책마다_온통청년_수정일과_수집한_날을_넘긴다():
    from datetime import UTC, datetime

    fresh = doc("p1", "청년 월세 지원").model_copy(
        update={
            "updated_at": "2026-11-05 17:16:25",
            # 서울 기준으로는 12월 3일 오전 1시
            "ingested_at": datetime(2026, 12, 2, 16, 0, tzinfo=UTC),
        }
    )
    unknown = doc("p2", "청년 교통비 지원").model_copy(update={"updated_at": "수정일 없음"})

    result = benefits.judge(INPUT, [fresh, unknown])

    days = {b.benefit_id: b.source_updated_at for b in result.benefits}
    assert days == {"p1": date(2026, 11, 5), "p2": None}
    assert result.collected_at == date(2026, 12, 3)
    assert benefits.judge(INPUT, [unknown]).collected_at is None
