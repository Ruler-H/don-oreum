"""혜택 탐색 에이전트 테스트. Gemini 와 벡터 검색은 mock 한다."""

from datetime import date
from unittest.mock import MagicMock, patch

import pytest

from agents import benefits
from agents.benefits import BenefitJudgements, PolicyJudgement
from agents.llm import LLMError
from agents.schemas import BenefitInput, BenefitType, Eligibility, PolicyDoc, UserProfile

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


def judgement(no, eligibility, value=0, unmet=()):
    return PolicyJudgement(
        policy_no=no,
        eligibility=eligibility,
        benefit_type=BenefitType.HOUSING,
        estimated_monthly_value=value,
        related_categories=["주거"],
        conditions=["제주 거주 청년"],
        unmet_conditions=list(unmet),
    )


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


def test_나이는_코드가_판정하고_나머지는_Gemini_가_판정한다():
    docs = [
        doc("p1", "청년월세 지원"),
        doc("p2", "희망충전 월세", min_age=35, max_age=39),
        doc("p3", "신혼부부 전세 이자"),
    ]
    response = BenefitJudgements(
        policies=[
            judgement(1, Eligibility.NEEDS_CHECK, 200_000, ["무주택 확인"]),
            judgement(2, Eligibility.INELIGIBLE, 0, ["신혼부부 전용"]),
        ]
    )
    with patch.object(benefits, "generate_json", return_value=response) as llm:
        result = benefits.judge(INPUT, docs, query="q")

    prompt = llm.call_args.args[0]
    # 나이로 탈락한 정책은 Gemini 에 보내지 않는다
    assert "청년월세 지원" in prompt and "희망충전 월세" not in prompt
    assert llm.call_args.kwargs["temperature"] == 0
    by_id = {b.benefit_id: b for b in result.benefits}
    assert by_id["p1"].eligibility == Eligibility.NEEDS_CHECK
    assert by_id["p1"].estimated_monthly_value == 200_000
    assert by_id["p2"].eligibility == Eligibility.INELIGIBLE
    assert by_id["p2"].unmet_conditions == ["나이 조건(만 35~39세) 밖"]
    assert by_id["p3"].eligibility == Eligibility.INELIGIBLE  # Gemini 판정 2번 = p3
    assert result.ai_explained is True
    assert result.query == "q"


def test_받을_수_있음_확인_필요_해당_없음_순으로_정렬한다():
    docs = [doc("p1", "a"), doc("p2", "b"), doc("p3", "c")]
    response = BenefitJudgements(
        policies=[
            judgement(1, Eligibility.INELIGIBLE, 0, ["x"]),
            judgement(2, Eligibility.NEEDS_CHECK, 100_000, ["y"]),
            judgement(3, Eligibility.ELIGIBLE, 50_000, ["무시됨"]),
        ]
    )
    with patch.object(benefits, "generate_json", return_value=response):
        result = benefits.judge(INPUT, docs)

    assert [b.benefit_id for b in result.benefits] == ["p3", "p2", "p1"]
    assert result.benefits[0].unmet_conditions == []  # 받을 수 있음이면 미충족 조건 없음


def test_월_금액은_상한으로_자르고_미충족_조건이_없으면_채운다():
    response = BenefitJudgements(policies=[judgement(1, Eligibility.NEEDS_CHECK, 9_000_000)])
    with patch.object(benefits, "generate_json", return_value=response):
        [b] = benefits.judge(INPUT, [doc("p1", "a")]).benefits

    assert b.estimated_monthly_value == benefits.MAX_MONTHLY_VALUE
    assert b.unmet_conditions == ["자격 조건 확인 필요"]


def test_Gemini_가_실패하면_모두_확인_필요로_둔다():
    with patch.object(benefits, "generate_json", side_effect=LLMError("down")):
        result = benefits.judge(INPUT, [doc("p1", "청년 전월세 대출보증")])

    assert result.ai_explained is False
    assert result.benefits[0].eligibility == Eligibility.NEEDS_CHECK
    assert result.benefits[0].estimated_monthly_value == 0


@pytest.mark.parametrize(
    ("url", "expected"), [("https://www.jeju.go.kr/a", "https://www.jeju.go.kr/a"), ("없음", None)]
)
def test_신청_URL_이_이상하면_비운다(url, expected):
    with patch.object(benefits, "generate_json", side_effect=LLMError("x")):
        [b] = benefits.judge(INPUT, [doc("p1", "a", url=url)]).benefits

    assert (str(b.apply_url) if b.apply_url else None) == expected


def test_가구원_수를_알면_기준_중위소득과_소득_비율을_판정에_넘긴다():
    from agents.benefits import _income_facts
    from agents.tests.test_spending import PROFILE

    p = PROFILE.model_copy(update={"household_size": 1, "monthly_net_income": 2_300_000})

    facts = _income_facts(p)

    assert facts["가구 기준 중위소득(2026)"] == "1인 가구 월 256만 4,238원"
    assert facts["가구 소득 ÷ 기준 중위소득"].startswith("약 90% (1인 가구라 본인 실수령액")
    assert _income_facts(PROFILE.model_copy(update={"household_size": None})) == {
        "소득 분위": "정보 없음"
    }


def test_여러_명이_사는_가구는_가구_월_소득으로_비율을_구하고_모르면_비율을_주지_않는다():
    from agents.benefits import _income_facts
    from agents.tests.test_spending import PROFILE

    # 바다: 부모·동생과 사는 4인 가구, 가구 월 소득 650만 원
    with_family = PROFILE.model_copy(
        update={"household_size": 4, "monthly_net_income": 1_800_000, "household_income": 6_500_000}
    )
    facts = _income_facts(with_family)
    assert facts["가구 기준 중위소득(2026)"] == "4인 가구 월 649만 4,738원"
    assert facts["가구 월 소득"] == "650만 원"
    assert facts["가구 소득 ÷ 기준 중위소득"].startswith("약 100% (가구 월 소득")

    # 본인 소득만으로 4인 가구 중위소득과 비교하면 소득이 낮아 보이므로 비율을 주지 않는다
    unknown = _income_facts(with_family.model_copy(update={"household_income": None}))
    assert unknown["가구 소득 ÷ 기준 중위소득"].startswith("정보 없음")


def test_페르소나_프로필도_혼인_가구원_가구_소득을_판정_프롬프트에_넣는다():
    profile = INPUT.profile.model_copy(
        update={"marital_status": "미혼", "household_size": 4, "household_income": 6_500_000}
    )
    llm = MagicMock(side_effect=LLMError("x"))
    with patch.object(benefits, "generate_json", llm):
        benefits.judge(INPUT.model_copy(update={"profile": profile}), [doc("p1", "a")])

    prompt = llm.call_args.args[0]
    assert '"혼인": "미혼"' in prompt
    assert '"가구원 수": "4명"' in prompt
    assert "약 100% (가구 월 소득" in prompt
    assert '"본인 연 소득(추정)": ' in prompt


def _judgement(eligibility, unmet, limit):
    return PolicyJudgement(
        policy_no=1,
        eligibility=eligibility,
        benefit_type=BenefitType.HOUSING,
        estimated_monthly_value=200_000,
        conditions=["중위소득 기준"],
        unmet_conditions=unmet,
        median_income_limit=limit,
    )


@pytest.mark.parametrize(
    ("eligibility", "unmet", "limit", "ratio", "expected", "expected_unmet"),
    [
        # 하늘(약 90%)·청년월세(60% 이하): Gemini 가 확인 필요라 해도 코드가 해당 없음
        (
            Eligibility.NEEDS_CHECK,
            ["기준 중위소득 60% 이하 여부 확인 필요", "세대주 여부 확인 필요"],
            60,
            90,
            Eligibility.INELIGIBLE,
            ["가구 기준 중위소득 60% 이하 (현재 약 90%)", "세대주 여부 확인 필요"],
        ),
        # 바다(약 100%)·청년미래적금(200% 이하): 소득만 남았으면 받을 수 있음
        (
            Eligibility.NEEDS_CHECK,
            ["가구 중위소득 200% 이하 여부 확인 필요"],
            200,
            100,
            Eligibility.ELIGIBLE,
            [],
        ),
        # 소득은 충족해도 다른 조건이 남으면 확인 필요 그대로
        (
            Eligibility.NEEDS_CHECK,
            ["중위소득 250% 이하 확인", "청년희망적금 가입 유지 여부"],
            250,
            100,
            Eligibility.NEEDS_CHECK,
            ["청년희망적금 가입 유지 여부"],
        ),
        # 기준과 10%p 안: 받을 수 있다고 했어도 확인 필요
        (
            Eligibility.ELIGIBLE,
            [],
            100,
            95,
            Eligibility.NEEDS_CHECK,
            ["가구 기준 중위소득 100% 이하 (현재 약 95%): 기준과 가까워 확인 필요"],
        ),
        # 원가구(부모) 소득 조건은 코드가 판정하지 않는다
        (
            Eligibility.NEEDS_CHECK,
            ["원가구 소득 기준 중위소득 100% 이하 여부 미확인"],
            200,
            100,
            Eligibility.NEEDS_CHECK,
            ["원가구 소득 기준 중위소득 100% 이하 여부 미확인"],
        ),
        # 기준이 없거나 비율을 모르면 Gemini 판정 그대로
        (Eligibility.NEEDS_CHECK, ["소득 확인"], None, 90, Eligibility.NEEDS_CHECK, ["소득 확인"]),
        (Eligibility.NEEDS_CHECK, ["소득 확인"], 60, None, Eligibility.NEEDS_CHECK, ["소득 확인"]),
    ],
)
def test_중위소득_기준은_코드가_비율과_비교해_판정한다(
    eligibility, unmet, limit, ratio, expected, expected_unmet
):
    judged = benefits._income_rule(_judgement(eligibility, unmet, limit), ratio)

    assert judged.eligibility == expected
    assert judged.unmet_conditions == expected_unmet


def test_판정에_가구_소득_비율을_적용한다():
    profile = INPUT.profile.model_copy(
        update={"household_size": 1, "monthly_net_income": 2_300_000}
    )
    inp = INPUT.model_copy(update={"profile": profile})
    result = BenefitJudgements(
        policies=[_judgement(Eligibility.NEEDS_CHECK, ["중위소득 60% 이하 확인"], 60)]
    )
    with patch.object(benefits, "generate_json", return_value=result):
        [b] = benefits.judge(inp, [doc("p1", "a")]).benefits

    assert b.eligibility == Eligibility.INELIGIBLE
    assert b.unmet_conditions == ["가구 기준 중위소득 60% 이하 (현재 약 90%)"]


def test_신규_가입이_끝난_정책은_판정하지_않고_해당_없음과_이유를_보여_준다():
    closed = doc("20250618005400111001", "청년 자산형성 지원(청년도약계좌)")
    llm = MagicMock(side_effect=LLMError("x"))
    with patch.object(benefits, "generate_json", llm):
        [b] = benefits.judge(INPUT, [closed]).benefits

    llm.assert_not_called()
    assert b.eligibility == Eligibility.INELIGIBLE
    assert b.unmet_conditions == ["2025년 12월 31일 신규 가입 종료 (후속 상품: 청년미래적금)"]


def test_자격이_되어도_모집_기간이_지난_정책_적금은_신청_안내를_붙인다():
    future = doc("20260605005400113228", "청년미래적금", scope="national")
    result = BenefitJudgements(policies=[judgement(1, Eligibility.ELIGIBLE)])
    with patch.object(benefits, "generate_json", return_value=result):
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


def _eligible(benefit_type=BenefitType.HOUSING):
    return BenefitJudgements(
        policies=[
            PolicyJudgement(
                policy_no=1,
                eligibility=Eligibility.ELIGIBLE,
                benefit_type=benefit_type,
                estimated_monthly_value=0,
                conditions=["만 19~34세"],
            )
        ]
    )


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("청년 전월세 대출보증", BenefitType.LOAN),
        ("청년전용 보증부 월세대출", BenefitType.LOAN),
        ("청년 전세 보증금 이자 지원", BenefitType.HOUSING),  # 보증금 지원은 대출이 아니다
    ],
)
def test_대출_보증은_Gemini_분류와_상관없이_loan(name, expected):
    with patch.object(benefits, "generate_json", return_value=_eligible()):
        [b] = benefits.judge(INPUT, [doc("p1", name)]).benefits

    assert b.benefit_type == expected


def test_신청_URL_이_없으면_참고_사이트를_scheme_붙여_링크로():
    loan = doc("p1", "청년 전월세 대출보증").model_copy(update={"ref_url": "www.hf.go.kr"})
    with patch.object(benefits, "generate_json", return_value=_eligible()):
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
    with patch.object(benefits, "generate_json", side_effect=LLMError("x")):
        result = benefits.judge(INPUT.model_copy(update={"profile": family}), [doc("p1", "a")])
    assert result.income_basis == benefits.income_basis(family)
