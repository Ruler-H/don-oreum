"""에이전트 계약 검증 테스트. 예시 값은 합성 페르소나 '하늘'(u001)의 3개월 평균이다."""

from datetime import date

import pytest
from pydantic import ValidationError

from agents.schemas import (
    ActionType,
    AdvisorRequest,
    AdvisorResponse,
    Benefit,
    BenefitInput,
    BenefitSearchResult,
    BenefitType,
    CategorySpending,
    Eligibility,
    GuardrailInput,
    GuardrailIssue,
    GuardrailResult,
    Leak,
    LeakType,
    PlanAction,
    PlannerInput,
    PreferentialCondition,
    ProductCandidate,
    ProductComparison,
    ProductInput,
    SavingsGoal,
    SavingsPlan,
    Severity,
    SpendingAnalysis,
    SpendingInput,
    UserProfile,
    Verdict,
)

PROFILE = UserProfile(
    user_id="u001",
    nickname="하늘",
    age=26,
    region="제주시 노형동",
    job="IT 스타트업 신입 개발자",
    employment_type="정규직",
    monthly_net_income=2_300_000,
    pay_day=25,
    housing_type="원룸 월세",
    monthly_rent=450_000,
    has_car=True,
)
GOAL = SavingsGoal(description="1년 안에 비상금 1,000만 원", target_amount=10_000_000, months=12)

LEAK_DELIVERY = Leak(
    leak_type=LeakType.DELIVERY,
    category="식비",
    subcategory="배달",
    monthly_amount=329_000,
    monthly_count=14,
    reducible_amount=150_000,
    reason="심야 배달이 월 14회로 외식 대비 2배 이상 비쌉니다.",
    evidence_tx_ids=["u001-0012", "u001-0031"],
)
LEAK_SUBSCRIPTION = Leak(
    leak_type=LeakType.SUBSCRIPTION,
    category="구독",
    subcategory="OTT",
    monthly_amount=50_690,
    monthly_count=4,
    reducible_amount=31_900,
    reason="OTT 2개와 음원 구독이 겹칩니다.",
)

SPENDING = SpendingAnalysis(
    user_id="u001",
    period_start=date(2026, 9, 1),
    period_end=date(2026, 11, 30),
    monthly_income=2_300_000,
    monthly_spending=1_970_000,
    savings_capacity=330_000,
    category_breakdown=[
        CategorySpending(category="식비", monthly_amount=540_000, share=0.27),
        CategorySpending(category="주거", monthly_amount=450_000, share=0.23),
    ],
    leaks=[LEAK_DELIVERY, LEAK_SUBSCRIPTION],
)

BENEFIT = Benefit(
    benefit_id="jeju-youth-transport",
    name="제주 청년 교통비 지원(예시)",
    provider="제주특별자치도",
    benefit_type=BenefitType.TRANSPORT,
    eligibility=Eligibility.NEEDS_CHECK,
    estimated_monthly_value=20_000,
    related_categories=["교통"],
    conditions=["제주 거주 19~39세"],
    unmet_conditions=["소득 기준 증빙 필요"],
    source="youth_benefits 2026-11 기준 (예시)",
)

CANDIDATE = ProductCandidate(
    fin_co_no="0010001",
    product_code="WR0001",
    bank_name="제주은행",
    product_name="예시 적금",
    save_term_months=12,
    reserve_type="자유적립식",
    rate_type="단리",
    base_rate=3.0,
    max_rate=5.0,
    expected_rate=4.0,
    monthly_deposit=500_000,
    max_monthly_limit=1_000_000,
    expected_after_tax_interest=110_000,
    expected_maturity_amount=6_110_000,
    preferential_conditions=[
        PreferentialCondition(text="급여이체 시 +1.0%p", rate_bonus=1.0, achievable=True),
        PreferentialCondition(
            text="카드 실적 30만 원 이상 +1.0%p", rate_bonus=1.0, achievable=None
        ),
    ],
)
PRODUCTS = ProductComparison(
    monthly_deposit=500_000,
    term_months=12,
    candidates=[CANDIDATE],
    recommended_product_code="WR0001",
)
BENEFITS = BenefitSearchResult(user_id="u001", benefits=[BENEFIT])

PLAN = SavingsPlan(
    user_id="u001",
    goal=GOAL,
    monthly_saving_target=500_000,
    actions=[
        PlanAction(
            order=1,
            action_type=ActionType.CUT_SPENDING,
            title="심야 배달 주 2회로 줄이기",
            detail="",
            monthly_impact=150_000,
            ref_id="delivery",
        ),
        PlanAction(
            order=2,
            action_type=ActionType.OPEN_PRODUCT,
            title="예시 적금 월 50만 원",
            detail="",
            monthly_impact=500_000,
            ref_id="WR0001",
        ),
    ],
    projected_amount=6_110_000,
    achieves_goal=False,
    months_to_goal=20,
    summary="지금 여력으로는 12개월에 611만 원까지 모을 수 있습니다.",
)


def test_전체_흐름의_계약을_순서대로_만들_수_있다():
    # 지출 분석과 혜택 탐색은 프로필만으로 병렬 시작, 상품 비교는 지출 분석 뒤
    SpendingInput(profile=PROFILE, period_start=date(2026, 9, 1), period_end=date(2026, 11, 30))
    BenefitInput(profile=PROFILE)
    ProductInput(profile=PROFILE, goal=GOAL, spending=SPENDING)
    planner_input = PlannerInput(
        profile=PROFILE, goal=GOAL, spending=SPENDING, benefits=BENEFITS, products=PRODUCTS
    )
    GuardrailInput(planner_input=planner_input, plan=PLAN)
    response = AdvisorResponse(
        request=AdvisorRequest(user_id="u001", goal=GOAL),
        spending=SPENDING,
        benefits=BENEFITS,
        products=PRODUCTS,
        plan=PLAN,
        guardrail=GuardrailResult(verdict=Verdict.PASS, disclaimers=["예시 고지"]),
    )

    assert response.spending.reducible_total == 181_900


def test_JSON_왕복이_같은_객체를_만든다():
    restored = SpendingAnalysis.model_validate_json(SPENDING.model_dump_json())

    assert restored == SPENDING


@pytest.mark.parametrize(
    "model",
    [SpendingAnalysis, BenefitSearchResult, ProductComparison, SavingsPlan, GuardrailResult],
)
def test_LLM_구조화_출력용_JSON_스키마를_만들_수_있다(model):
    schema = model.model_json_schema()

    assert schema["type"] == "object"
    assert schema["additionalProperties"] is False


def test_계약에_없는_필드는_거부한다():
    with pytest.raises(ValidationError, match="extra_forbidden"):
        SavingsGoal.model_validate(
            {"description": "x", "target_amount": 1, "months": 1, "note": "모르는 필드"}
        )


def test_저축_여력은_수입에서_지출을_뺀_값이어야_한다():
    with pytest.raises(ValidationError, match="savings_capacity"):
        SpendingAnalysis.model_validate(SPENDING.model_dump() | {"savings_capacity": 999})


def test_줄일_수_있는_금액은_항목_지출을_넘을_수_없다():
    with pytest.raises(ValidationError, match="reducible_amount"):
        Leak.model_validate(LEAK_DELIVERY.model_dump() | {"reducible_amount": 400_000})


def test_확인이_필요한_혜택은_미충족_조건이_있어야_한다():
    with pytest.raises(ValidationError, match="unmet_conditions"):
        Benefit.model_validate(BENEFIT.model_dump() | {"unmet_conditions": []})


@pytest.mark.parametrize(
    "update",
    [
        {"expected_rate": 6.0},  # 최고 금리 초과
        {"monthly_deposit": 2_000_000, "expected_maturity_amount": 24_110_000},  # 월 한도 초과
        {"expected_maturity_amount": 7_000_000},  # 원금 + 이자 불일치
    ],
)
def test_상품_후보의_금리와_금액_관계를_검증한다(update):
    with pytest.raises(ValidationError):
        ProductCandidate.model_validate(CANDIDATE.model_dump() | update)


def test_추천_상품은_후보_안에_있어야_한다():
    with pytest.raises(ValidationError, match="recommended_product_code"):
        ProductComparison.model_validate(PRODUCTS.model_dump() | {"recommended_product_code": "X"})


def test_목표_달성_여부는_예상_금액과_일치해야_한다():
    with pytest.raises(ValidationError, match="achieves_goal"):
        SavingsPlan.model_validate(PLAN.model_dump() | {"achieves_goal": True})


def test_실행_순서는_1부터_이어져야_한다():
    actions = [a.model_dump() for a in PLAN.actions]
    actions[1]["order"] = 3
    with pytest.raises(ValidationError, match="order"):
        SavingsPlan.model_validate(PLAN.model_dump() | {"actions": actions})


def test_가드레일_판정은_오류_이슈와_일치해야_한다():
    error = GuardrailIssue(
        rule_id="NUM_CAPACITY", severity=Severity.ERROR, path="plan", message="여력 초과"
    )
    with pytest.raises(ValidationError):
        GuardrailResult(verdict=Verdict.PASS, issues=[error])
    with pytest.raises(ValidationError):
        GuardrailResult(verdict=Verdict.REVISE, issues=[])

    assert GuardrailResult(verdict=Verdict.REVISE, issues=[error]).verdict == Verdict.REVISE


def test_가드레일을_통과하지_못한_계획은_응답이_될_수_없다():
    error = GuardrailIssue(rule_id="R", severity=Severity.ERROR, path="plan", message="x")
    with pytest.raises(ValidationError, match="가드레일"):
        AdvisorResponse(
            request=AdvisorRequest(user_id="u001", goal=GOAL),
            spending=SPENDING,
            benefits=BENEFITS,
            products=PRODUCTS,
            plan=PLAN,
            guardrail=GuardrailResult(verdict=Verdict.BLOCK, issues=[error]),
        )


def test_분석_기간은_시작이_끝보다_늦을_수_없다():
    with pytest.raises(ValidationError, match="period_start"):
        SpendingInput(profile=PROFILE, period_start=date(2026, 12, 1), period_end=date(2026, 9, 1))
