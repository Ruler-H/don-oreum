"""정부 기여금 적금(청년미래적금) 비교 테스트."""

from datetime import date

import pytest

from agents import policy_savings
from agents.policy_savings import FUTURE_SAVINGS
from agents.schemas import (
    Benefit,
    BenefitSearchResult,
    BenefitType,
    Eligibility,
    ProductComparison,
    SavingsGoal,
)
from agents.tests.test_planner import candidate

AFTER_ROUND_2 = date(2026, 12, 2)
IN_ROUND_2 = date(2026, 10, 10)
GOAL = SavingsGoal(description="첫 적금 시작", target_amount=3_600_000, months=12)


def future(eligibility=Eligibility.ELIGIBLE):
    return Benefit(
        benefit_id=FUTURE_SAVINGS.policy_id,
        name="청년미래적금",
        provider="금융위원회",
        benefit_type=BenefitType.ASSET_MATCHING,
        eligibility=eligibility,
        estimated_monthly_value=0,
        conditions=["총급여 7,500만원 이하"],
        unmet_conditions=[] if eligibility == Eligibility.ELIGIBLE else ["소득 확인"],
        source="테스트",
    )


def comparison(deposit=300_000):
    return ProductComparison(
        monthly_deposit=deposit,
        term_months=12,
        candidates=[candidate(min(deposit, 1_000_000))],
        recommended_product_code="KAKAO",
    )


def benefits(*items):
    return BenefitSearchResult(user_id="u003", benefits=list(items))


def test_같은_월_납입액과_36개월로_정부_기여금을_더해_추천_적금과_비교한다():
    option = policy_savings.option(benefits(future()), comparison(), GOAL, AFTER_ROUND_2)

    assert option is not None
    # 30만 원 × 36개월: 원금 1,080만 + 비과세 이자(연 5% 단리) 83만 2,500 + 기여금 6% 64만 8,000
    assert (option.interest, option.government_contribution, option.maturity_amount) == (
        832_500,
        648_000,
        12_280_500,
    )
    # 카카오뱅크 연 5%가 36개월 이어진다고 보고 세후(15.4%) 이자
    assert option.compare_maturity_amount == 11_504_300
    assert option.extra_amount == 776_200
    assert option.compare_product_code == "KAKAO"


def test_월_한도를_넘는_납입액은_50만_원으로_맞춘다():
    option = policy_savings.option(benefits(future()), comparison(590_000), GOAL, AFTER_ROUND_2)

    assert option is not None
    assert option.monthly_deposit == 500_000
    assert any("50만 원 기준으로 비교" in n for n in option.notes)


def test_목표_기간이_만기보다_짧으면_알린다():
    option = policy_savings.option(benefits(future()), comparison(), GOAL, AFTER_ROUND_2)
    long_goal = GOAL.model_copy(update={"months": 36})
    long_option = policy_savings.option(benefits(future()), comparison(), long_goal, AFTER_ROUND_2)

    assert option is not None and long_option is not None
    assert any("목표 기간(12개월)보다 길어요" in n for n in option.notes)
    assert not any("목표 기간" in n for n in long_option.notes)


def test_모집_기간이_지나면_다음_모집_안내를_붙인다():
    closed = policy_savings.option(benefits(future()), comparison(), GOAL, AFTER_ROUND_2)
    opened = policy_savings.option(benefits(future()), comparison(), GOAL, IN_ROUND_2)

    assert closed is not None and opened is not None
    assert closed.open_now is False
    assert "2차 모집(2026년 10월 7~16일)이 끝났고" in (closed.application_note or "")
    assert "3차 모집은 2027년" in (closed.application_note or "")
    assert opened.open_now is True and opened.application_note is None


def test_자격이_확인되지_않았거나_추천_적금이_없으면_비교하지_않는다():
    empty = ProductComparison(monthly_deposit=0, term_months=12, candidates=[])

    assert (
        policy_savings.option(benefits(future(Eligibility.NEEDS_CHECK)), comparison(), GOAL) is None
    )
    assert policy_savings.option(benefits(), comparison(), GOAL) is None
    assert policy_savings.option(benefits(future()), empty, GOAL) is None


def test_attach_는_상품_비교_결과에_붙인다():
    result = policy_savings.attach(comparison(), benefits(future()), GOAL, AFTER_ROUND_2)

    assert result.policy_option is not None
    assert result.candidates == comparison().candidates


def test_application_note_는_정책_적금이_아니면_없다():
    assert policy_savings.application_note("other", AFTER_ROUND_2) is None
    assert policy_savings.application_note(FUTURE_SAVINGS.policy_id, IN_ROUND_2) is None
    first_only = policy_savings.application_note(FUTURE_SAVINGS.policy_id, date(2026, 8, 1))
    assert first_only is not None and first_only.startswith("지금은 신청 기간이 아니에요. 1차 모집")


def test_회사_규모가_중소기업이면_우대형_기여금으로_바로_계산한다():
    from agents.tests.test_policy_rules import EUNBYEOL

    sme = EUNBYEOL.model_copy(update={"company_size": "중소기업"})
    general = policy_savings.option(
        benefits(future()), comparison(500_000), GOAL, AFTER_ROUND_2, None
    )
    option = policy_savings.option(
        benefits(future()), comparison(500_000), GOAL, AFTER_ROUND_2, sme
    )

    assert general is not None and option is not None
    assert option.preferred_applied
    assert option.contribution_rate == 12.0
    assert option.government_contribution == 2_160_000  # 월 50만 원 × 36개월 × 12%
    # 수령액·차액도 우대형 기준 (일반형보다 108만 원 더)
    assert option.maturity_amount == general.maturity_amount + 1_080_000
    assert option.extra_amount == general.extra_amount + 1_080_000
    assert option.preferred_extra_contribution is None  # 조건부 '더 붙어요' 문장은 없다
    assert (option.preferred_note or "").startswith("회사 규모(중소기업)와 소득으로")


def test_회사_규모를_모르면_일반형으로_계산하고_중소기업이면_더_받는_기여금을_알린다():
    from agents.tests.test_policy_rules import BADA, EUNBYEOL

    unknown = EUNBYEOL.model_copy(update={"company_size": None})
    option = policy_savings.option(
        benefits(future()), comparison(500_000), GOAL, AFTER_ROUND_2, unknown
    )
    bada = policy_savings.option(benefits(future()), comparison(), GOAL, AFTER_ROUND_2, BADA)

    assert option is not None and bada is not None
    assert not option.preferred_applied and option.contribution_rate == 6.0
    # 월 50만 원 × 36개월 × (12% − 6%)
    assert option.preferred_extra_contribution == 1_080_000
    assert "회사가 중소기업이고" in (option.preferred_note or "")
    assert not any("우대형이면" in n for n in option.notes)  # 일반 안내 대신 개인화 문장
    # 바다는 공공기관이라 우대형 대상이 아님
    assert not bada.preferred_applied and bada.preferred_extra_contribution is None
    assert any("우대형이면" in n for n in bada.notes)


def test_우대형은_소득이_높거나_고용_형태를_모르면_보이지_않는다():
    from agents.tests.test_policy_rules import HANEUL

    rich = HANEUL.model_copy(update={"monthly_net_income": 3_100_000})  # 연 3,720만 원
    guest = HANEUL.model_copy(update={"employment_type": "입력 안 함"})

    assert policy_savings.maybe_preferred(rich) is False
    assert policy_savings.maybe_preferred(guest) is False


@pytest.mark.parametrize(
    ("monthly", "rate", "condition"),
    [
        # 세후 연 4,800만 원: 세전으로 어림해도 6,000만 원 이하 → 기여금 확실
        (4_000_000, 6.0, None),
        # 세후 연 5,400만 원: 세전은 6,000만 원을 넘을 수 있음 → 6% 로 계산하되 조건부
        (4_500_000, 6.0, "총급여 6,000만 원 이하일 때 (세후 연 5,400만 원으로는 확인 필요)"),
        # 세후 연 6,012만 원: 총급여도 넘음 → 기여금 없이 비과세만 (실제로는 자격이 '확인 필요')
        (5_010_000, 0.0, None),
    ],
)
def test_기여금은_총급여_6000만_원_이하만_세후로_알_수_없으면_조건부(monthly, rate, condition):
    """금융위원회 2026-09-16 보도자료: 일반형 기여금은 총급여 6,000만 원 이하."""
    from agents.tests.test_policy_rules import BADA

    profile = BADA.model_copy(update={"monthly_net_income": monthly})
    option = policy_savings.option(
        benefits(future()), comparison(500_000), GOAL, AFTER_ROUND_2, profile
    )

    assert option is not None
    assert option.contribution_rate == rate
    assert option.government_contribution == int(18_000_000 * rate / 100)
    assert option.contribution_condition == condition
    assert any("세후 월 소득으로 어림" in n for n in option.notes)
    if condition:
        assert any("넘는지 알 수 없어 기여금 6%로 계산" in n for n in option.notes)
    # 세 경우 모두 우대형 소득 기준(3,600만 원)을 넘어 '우대형이면' 안내는 없다
    assert not any("우대형이면" in n for n in option.notes)
    if rate == 0:
        assert any("기여금 없이 이자 비과세만 받는 것으로" in n for n in option.notes)
        assert option.preferred_extra_contribution is None
