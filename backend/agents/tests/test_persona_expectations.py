"""페르소나별 기대 결과 (docs/persona-expectations.md) 실데이터 검증.

실제 BigQuery·Gemini 를 쓰므로 기본 테스트에서는 빠진다.

    gcloud auth application-default login
    pdm run test-live            # = pytest -m live

테스트 이름의 ID(H1, E3, C5 …)는 문서의 ID 와 같다.
"""

import asyncio
import re

import google.auth
import pytest
from django.conf import settings

from agents import conditions, guardrail, orchestrator, products, tools
from agents.calculator import after_tax, savings_interest
from agents.narration import won
from agents.orchestrator import UserPlan
from agents.schemas import (
    ActionType,
    BenefitType,
    Eligibility,
    GuardrailInput,
    LeakType,
    PlannerInput,
)
from agents.tools import parse_age_range
from core import bigquery as core_bigquery
from savings.services import list_savings_by_term

pytestmark = pytest.mark.live
PERSONAS = ("u001", "u002", "u003")
JOIN_MEMBERS: dict[str, dict[str, str | None]] = {}
UTILITY_JUDGED: list = []  # E4 용: 은별 조건에 맞는 상품 전체의 공과금 자동이체 우대 판정


@pytest.fixture(scope="module")
def results() -> dict[str, UserPlan]:
    """페르소나마다 실행 계획을 한 번씩 만든다 (테스트 설정의 가짜 프로젝트 대신 ADC 프로젝트)."""
    original = settings.GCP_PROJECT_ID
    settings.GCP_PROJECT_ID = google.auth.default()[1]
    core_bigquery.get_client.cache_clear()
    try:
        plans = {uid: asyncio.run(orchestrator.run_plan(uid)) for uid in PERSONAS}
        # C1 용: 후보 상품의 가입 대상 원문 (ProductCandidate 에는 없다)
        for uid, plan in plans.items():
            rows = list_savings_by_term(plan.products.term_months)
            JOIN_MEMBERS[uid] = {r["product_code"]: r.get("join_member") for r in rows}
        # E4 용: 비교 목록(은행마다 한 상품)에 그 조건이 없을 수 있어 조건에 맞는 상품 전체에서 판정
        r = plans["u002"]
        offers = tools.search_savings(
            r.products.term_months, r.products.monthly_deposit, age=r.profile.age, limit=50
        )
        structured = tools.get_saving_conditions([o.product_code for o in offers])
        UTILITY_JUDGED[:] = [
            p
            for saving in structured.values()
            for p in conditions.evaluate(saving, r.profile, r.spending)
            if p.condition_type == "utility_auto_debit"
        ]
        return plans
    finally:
        settings.GCP_PROJECT_ID = original
        core_bigquery.get_client.cache_clear()


@pytest.mark.parametrize("uid", PERSONAS)
def test_A0_실행_계획이_대체_결과_없이_만들어졌다(results, uid):
    """Gemini 가 느려 에이전트가 시간 한도를 넘기면 대체 결과가 들어가 뒤 검사가 한꺼번에 깨진다.

    그때 원인이 바로 보이도록 먼저 확인한다 (다시 돌리면 대개 통과).
    """
    r = results[uid]
    timings = [(s.agent, s.seconds) for s in r.steps]
    assert not r.degraded, f"대체 결과를 쓴 에이전트 {r.degraded} (단계 시간 {timings})"


def leak_types(r: UserPlan) -> list[LeakType]:
    return [leak.leak_type for leak in r.spending.leaks]


# ---------------------------------------------------------------------------
# 하늘 (u001)
# ---------------------------------------------------------------------------


def test_H1_새는_돈_1위는_심야_배달(results):
    top = results["u001"].spending.leaks[0]

    assert top.leak_type == LeakType.DELIVERY
    assert top.monthly_count >= 10
    assert top.reducible_amount >= 100_000


def test_H2_OTT_구독_중복이_새는_돈_목록에_있다(results):
    subs = [
        leak for leak in results["u001"].spending.leaks if leak.leak_type == LeakType.SUBSCRIPTION
    ]

    assert len(subs) == 1
    assert subs[0].subcategory == "OTT"


@pytest.mark.xfail(strict=True, reason="절감액순 4위라 TOP 3 밖. 순위·노출 방식 결정 필요")
def test_H3_OTT_구독_중복이_TOP3_와_실행_계획에_나온다(results):
    r = results["u001"]

    assert LeakType.SUBSCRIPTION in [leak.leak_type for leak in r.spending.top_leaks]
    assert "subscription" in [a.ref_id for a in r.plan.actions]


def test_H4_저축_여력과_월_납입액(results):
    r = results["u001"]

    assert 300_000 <= r.spending.savings_capacity <= 350_000
    expected = (r.spending.savings_capacity + r.spending.top_reducible_total) // 10_000 * 10_000
    assert r.products.monthly_deposit == expected == 590_000


def test_H5_목표_미달과_걸리는_기간을_알려_준다(results):
    plan = results["u001"].plan

    assert plan.achieves_goal is False
    assert 13 <= plan.months_to_goal <= 24


# ---------------------------------------------------------------------------
# 은별 (u002)
# ---------------------------------------------------------------------------


def test_E1_새는_돈_1위는_잦은_커피_결제(results):
    top = results["u002"].spending.leaks[0]

    assert (top.leak_type, top.subcategory) == (LeakType.SMALL_FREQUENT, "커피")
    assert top.monthly_count >= 15


def test_E2_구독_중복은_나오지_않는다(results):
    assert LeakType.SUBSCRIPTION not in leak_types(results["u002"])


def test_E3_적금만으로는_24개월_안에_못_모은다(results):
    loan = results["u002"].plan.loan_option

    assert loan is not None
    assert loan.house_goal.months == 24
    assert loan.months_without_loan is None or loan.months_without_loan > 24


def test_E4_자동이체_4건이면_공과금_자동이체_우대를_충족한다(results):
    r = results["u002"]
    assert r.spending.auto_debit_count == 4

    assert UTILITY_JUDGED, "공과금 자동이체 조건이 있는 상품이 없다"
    assert all(p.achievable is True for p in UTILITY_JUDGED)


def test_E5_청년_주거_자산형성_혜택이_나온다(results):
    found = [b for b in results["u002"].benefits.benefits if b.eligibility != "ineligible"]
    types = {b.benefit_type for b in found}

    assert "housing" in types, "청년 주거 혜택이 없다"
    assert "asset_matching" in types, "자산형성 혜택이 없다"
    assert any(re.search(r"전월세|전세|보증|임대", b.name) for b in found), "전세·보증금 관련 없음"


def test_E6_대출보증_시나리오로_계획과_적금이_직접_모을_돈에_맞춰진다(results):
    r = results["u002"]
    loan = r.plan.loan_option

    assert loan is not None, "전세 보증금 목표인데 대출보증 시나리오가 없다"
    assert loan.own_amount == r.goal.target_amount - loan.loan_amount
    # 계획·적금 비교는 직접 모을 돈 기준
    assert r.plan.goal.target_amount == loan.own_amount
    assert r.plan.goal.months == loan.months_to_own == r.products.term_months
    assert r.plan.achieves_goal is True
    actions = [a for a in r.plan.actions if a.ref_id == loan.benefit_id]
    assert len(actions) == 1 and actions[0].monthly_impact == 0
    assert won(loan.own_amount) in r.plan.summary


# ---------------------------------------------------------------------------
# 바다 (u003)
# ---------------------------------------------------------------------------


def test_B1_새는_돈_1위는_심야_쇼핑(results):
    top = results["u003"].spending.leaks[0]

    assert top.leak_type == LeakType.LATE_NIGHT
    assert top.reducible_amount >= 200_000


def test_B2_버스비는_새는_돈이_아니다(results):
    assert all(leak.category != "교통" for leak in results["u003"].spending.leaks)


def test_B3_월_30만_원_12개월로_목표를_이룬다(results):
    r = results["u003"]

    assert (r.products.monthly_deposit, r.products.term_months) == (300_000, 12)
    assert r.plan.achieves_goal is True
    assert r.plan.months_to_goal == 12


def test_B4_계약직_인턴도_급여_이체_우대를_충족한다(results):
    r = results["u003"]
    salary = [
        p
        for c in r.products.candidates
        for p in c.preferential_conditions
        if p.condition_type == "salary_transfer"
    ]

    assert salary, "급여 이체 조건이 있는 후보가 없다"
    assert all(p.achievable is True for p in salary)


def test_B5_대체_경로_상품은_보수적_금리로_계산한다(results):
    gyeongnam = [
        c for c in results["u003"].products.candidates if c.product_name.startswith("오면우대")
    ]
    if not gyeongnam:
        pytest.skip("대체 경로 상품이 이번 공시월 후보에 없음")

    assert gyeongnam[0].expected_rate < gyeongnam[0].max_rate


# ---------------------------------------------------------------------------
# 공통
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("uid", PERSONAS)
def test_C1_가입_나이가_안_맞는_상품은_후보에_없다(results, uid):
    age = results[uid].profile.age
    for c in results[uid].products.candidates:
        age_range = parse_age_range(JOIN_MEMBERS[uid].get(c.product_code))
        assert age_range is None or age_range[0] <= age <= age_range[1], c.product_name


@pytest.mark.parametrize("uid", PERSONAS)
def test_C2_금리_범위와_추천은_만기_수령액_최대(results, uid):
    p = results[uid].products

    assert p.candidates
    for c in p.candidates:
        assert c.base_rate <= c.expected_rate <= c.max_rate
    best = max(p.candidates, key=lambda c: c.expected_maturity_amount)
    assert p.recommended_product_code == best.product_code


@pytest.mark.parametrize("uid", PERSONAS)
def test_C3_월_목표_저축액은_가능한_금액을_넘지_않는다(results, uid):
    r = results[uid]

    limit = max(0, r.spending.savings_capacity) + r.spending.top_reducible_total
    assert r.plan.monthly_saving_target <= limit


@pytest.mark.parametrize("uid", PERSONAS)
def test_C4_먼저_저축하고_절감액_큰_순으로_줄인다(results, uid):
    r = results[uid]
    actions = r.plan.actions
    # 자격이 확인된 정부 매칭 저축(금액 0)은 적금보다 앞에 올 수 있다 (예: 바다의 청년미래적금)
    if actions[0].action_type == ActionType.APPLY_BENEFIT and actions[0].monthly_impact == 0:
        actions = actions[1:]
    first, *rest = actions

    assert first.action_type == ActionType.OPEN_PRODUCT
    assert first.ref_id == r.products.recommended_product_code
    assert first.monthly_impact == r.products.monthly_deposit
    cuts = [a.monthly_impact for a in rest if a.action_type == ActionType.CUT_SPENDING]
    assert cuts == sorted(cuts, reverse=True)


def _guard_input(r: UserPlan) -> GuardrailInput:
    return GuardrailInput(
        planner_input=PlannerInput(
            profile=r.profile,
            goal=r.plan.goal,
            spending=r.spending,
            benefits=r.benefits,
            products=r.products,
            housing_loan=r.plan.loan_option,
        ),
        plan=r.plan,
    )


@pytest.mark.parametrize("uid", PERSONAS)
def test_C5_문장_속_금액은_모두_계산값이다(results, uid):
    inp = _guard_input(results[uid])
    allowed = {won(v) for v in guardrail.allowed_amounts(inp)}

    invented = {
        m for _, text in guardrail.user_texts(inp) for m in guardrail.AMOUNT.findall(text)
    } - allowed
    assert not invented, f"계산값에 없는 금액: {invented}"


@pytest.mark.parametrize("uid", PERSONAS)
def test_C6_Gemini_설명이_적용되고_60초_안에_응답한다(results, uid):
    r = results[uid]

    assert (r.spending.ai_explained, r.products.ai_explained, r.plan.ai_explained) == (
        True,
        True,
        True,
    )
    assert r.total_seconds < 60


# ---------------------------------------------------------------------------
# 가드레일 (Sentinel)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("uid", PERSONAS)
def test_G1_가드레일을_통과하고_error_이슈가_없다(results, uid):
    g = results[uid].guardrail

    assert g.verdict == "pass", [i.message for i in g.issues]
    assert all(i.severity != "error" for i in g.issues)


@pytest.mark.parametrize("uid", PERSONAS)
def test_G2_고지_문구가_붙는다(results, uid):
    disclaimers = " ".join(results[uid].guardrail.disclaimers)

    for must in (
        "정보 제공용이며 금융 자문이 아닙니다",
        "합성 데이터 기반 데모",
        "공시 기준",
        "우대 금리",
        "운영 기관",
        "권유하지 않아요",
    ):
        assert must in disclaimers


@pytest.mark.parametrize("uid", PERSONAS)
def test_G3_확인_필요_혜택_신청은_확인이_필요하다고_밝힌다(results, uid):
    warnings = [i for i in results[uid].guardrail.issues if i.rule_id == "BENEFIT_NEEDS_CHECK"]

    assert not warnings, [i.message for i in warnings]


# ---------------------------------------------------------------------------
# 금액 계산 (틀리면 안 되는 것): 실제 금감원 상품·페르소나로 확인
# ---------------------------------------------------------------------------


def _candidates(r: UserPlan):
    assert r.products.candidates, "비교할 적금 후보가 없습니다"
    return r.products.candidates


@pytest.mark.parametrize("uid", PERSONAS)
def test_M1_만기_수령액은_단리_복리를_구분한_세후_금액이다(results, uid):
    for c in _candidates(results[uid]):
        assert c.rate_type in ("단리", "복리"), c.product_name
        pre_tax = savings_interest(
            c.monthly_deposit, c.save_term_months, c.expected_rate, c.rate_type
        )
        assert c.expected_after_tax_interest == after_tax(pre_tax)
        assert c.expected_after_tax_interest < pre_tax or pre_tax == 0  # 세금을 실제로 뗐다
        assert c.expected_maturity_amount == (
            c.monthly_deposit * c.save_term_months + c.expected_after_tax_interest
        )


@pytest.mark.parametrize("uid", PERSONAS)
def test_M2_월_납입액이_상품_월_한도를_넘지_않는다(results, uid):
    for c in _candidates(results[uid]):
        if c.max_monthly_limit:
            assert c.monthly_deposit <= c.max_monthly_limit, c.product_name


@pytest.mark.parametrize("uid", PERSONAS)
def test_M3_가입_기간은_목표_기간을_넘지_않는_가장_긴_기간이다(results, uid):
    r = results[uid]
    expected_term = products.saving_term(r.plan.goal.months)
    for c in _candidates(r):
        assert c.save_term_months == expected_term <= r.plan.goal.months, c.product_name


@pytest.mark.parametrize("uid", PERSONAS)
def test_M4_계획의_예상_금액은_추천_상품_만기액과_같은_계산이다(results, uid):
    r = results[uid]
    pick = next(
        c for c in r.products.candidates if c.product_code == r.products.recommended_product_code
    )
    assert r.plan.monthly_saving_target == r.products.monthly_deposit == pick.monthly_deposit
    if r.plan.goal.months == pick.save_term_months:
        assert r.plan.projected_amount == pick.expected_maturity_amount


def test_B6_바다는_정부_매칭_적금_자격이_확인되고_기여금을_더한_비교가_계획과_맞다(results):
    r = results["u003"]
    matching = [
        b
        for b in r.benefits.benefits
        if b.benefit_type == BenefitType.ASSET_MATCHING and b.eligibility == Eligibility.ELIGIBLE
    ]

    assert matching, "4인 가구·가구 소득 약 100% 인데 정부 매칭 적금이 받을 수 있음으로 나오지 않음"
    option = r.products.policy_option
    assert option is not None and option.benefit_id in {b.benefit_id for b in matching}
    assert option.compare_product_code == r.products.recommended_product_code
    assert option.extra_amount > 0
    # 신청 기간이면 첫 행동, 아니면 이번 달 적금 다음에 '다음 모집 때 신청'
    action = r.plan.actions[0 if option.open_now else 1]
    assert action.action_type == ActionType.APPLY_BENEFIT
    assert action.ref_id == option.benefit_id
    assert action.monthly_impact == 0
    assert won(option.extra_amount) in action.detail
    if not option.open_now:
        assert r.plan.actions[0].action_type == ActionType.OPEN_PRODUCT
