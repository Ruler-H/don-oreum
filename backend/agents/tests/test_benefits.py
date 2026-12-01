"""혜택 탐색 에이전트 테스트. Gemini 와 벡터 검색은 mock 한다."""

from datetime import date
from unittest.mock import patch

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
    assert facts["월 소득 ÷ 기준 중위소득"].startswith("약 90%")
    assert _income_facts(PROFILE.model_copy(update={"household_size": None})) == {
        "소득 분위": "정보 없음"
    }
