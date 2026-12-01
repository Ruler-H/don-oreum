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

from agents import orchestrator
from agents.narration import won
from agents.orchestrator import UserPlan
from agents.schemas import ActionType, LeakType
from agents.tools import parse_age_range
from core import bigquery as core_bigquery
from savings.services import list_savings_by_term

pytestmark = pytest.mark.live
PERSONAS = ("u001", "u002", "u003")
JOIN_MEMBERS: dict[str, dict[str, str | None]] = {}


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
        return plans
    finally:
        settings.GCP_PROJECT_ID = original
        core_bigquery.get_client.cache_clear()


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


def test_E3_24개월_적금과_목표_미달(results):
    r = results["u002"]

    assert r.products.term_months == 24
    assert r.plan.achieves_goal is False
    assert r.plan.months_to_goal is None or r.plan.months_to_goal > 24


def test_E4_자동이체_4건이면_공과금_자동이체_우대를_충족한다(results):
    r = results["u002"]
    assert r.spending.auto_debit_count == 4

    judged = [
        p
        for c in r.products.candidates
        for p in c.preferential_conditions
        if p.condition_type == "utility_auto_debit"
    ]
    assert judged, "공과금 자동이체 조건이 있는 후보가 없다"
    assert all(p.achievable is True for p in judged)


def test_E5_청년_주거_자산형성_혜택이_나온다(results):
    found = [b for b in results["u002"].benefits.benefits if b.eligibility != "ineligible"]
    types = {b.benefit_type for b in found}

    assert "housing" in types, "청년 주거 혜택이 없다"
    assert "asset_matching" in types, "자산형성 혜택이 없다"
    assert any(re.search(r"전월세|전세|보증|임대", b.name) for b in found), "전세·보증금 관련 없음"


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
    first, *rest = r.plan.actions

    assert first.action_type == ActionType.OPEN_PRODUCT
    assert first.ref_id == r.products.recommended_product_code
    assert first.monthly_impact == r.products.monthly_deposit
    cuts = [a.monthly_impact for a in rest if a.action_type == ActionType.CUT_SPENDING]
    assert cuts == sorted(cuts, reverse=True)


_AMOUNT = re.compile(r"\d[\d,]*만(?: [\d,]+원| 원)|\d[\d,]*원")


def _amounts_in_results(r: UserPlan) -> set[int]:
    """결과에 있는 모든 정수와, 문장에 쓰이는 파생값(연간·합계·부족분 등)."""
    values: set[int] = set()

    def walk(node):
        if isinstance(node, bool):
            return
        if isinstance(node, int):
            values.add(node)
        elif isinstance(node, dict):
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(r.model_dump())
    s = r.spending
    top_saving = s.top_reducible_total
    cuts = sum(a.monthly_impact for a in r.plan.actions if a.action_type == ActionType.CUT_SPENDING)
    values |= {leak.reducible_amount * 12 for leak in s.leaks}
    values |= {
        top_saving,
        top_saving * 12,
        s.savings_capacity + top_saving,
        max(0, r.goal.target_amount - r.plan.projected_amount),
        cuts,
    }
    return values


@pytest.mark.parametrize("uid", PERSONAS)
def test_C5_문장_속_금액은_모두_계산값이다(results, uid):
    r = results[uid]
    allowed = {won(v) for v in _amounts_in_results(r)}
    texts = [
        r.spending.summary,
        *(leak.reason for leak in r.spending.top_leaks),
        *(leak.tip for leak in r.spending.top_leaks),
        r.products.recommendation_reason,
        *(a.title for a in r.plan.actions),
        *(a.detail for a in r.plan.actions),
        r.plan.summary,
    ]

    invented = {m for t in texts for m in _AMOUNT.findall(t) if m not in allowed}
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
