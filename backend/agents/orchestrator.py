"""오케스트레이터: MCP 도구 + 병렬 실행으로 "이번 달 실행 계획"을 만든다.

    1단계 데이터 (MCP 도구 4개 병렬)
        get_user_profile ∥ get_savings_goal ∥ get_monthly_spending ∥ find_leaks
    2단계 분석 (병렬)
        지출 분석 설명(Gemini)
        ∥ 혜택 탐색: search_policies 3개(프로필·목표·자산형성) 병렬 → 나이 규칙 → 자격 판정(Gemini)
        ∥ 상품 비교: search_savings → get_saving_conditions (MCP) → 규칙 판정 → 추천 이유(Gemini)
    3단계 플래너 (Gemini 문장, 숫자는 코드)
    4단계 가드레일: 규칙 + Gemini 검사 → 문제 있으면 한 번 고쳐 재검사 → 남으면 block

상품 비교·플래너는 숫자만 필요하므로, 지출 분석의 설명 문장을 기다리지 않고
숫자(spending.numbers_only)로 바로 시작한다.
"""

import asyncio
import time
from collections.abc import Awaitable

from django.core.cache import cache
from pydantic import Field

from agents import benefits as benefit_agent
from agents import guardrail, planner, products, spending
from agents.mcp_client import DonOreumTools
from agents.schemas import (
    BenefitInput,
    BenefitSearchResult,
    Contract,
    GuardrailInput,
    GuardrailResult,
    Leak,
    PlannerInput,
    ProductComparison,
    SavingsGoal,
    SavingsPlan,
    Severity,
    SpendingAnalysis,
    SpendingSummary,
    UserProfile,
    Verdict,
)
from agents.services import CACHE_SECONDS, override_goal
from agents.tools import DEFAULT_MONTHS


class StepTiming(Contract):
    step: str
    started_at: float = Field(description="요청 시작 후 몇 초에 시작했는지")
    seconds: float = Field(description="걸린 시간(초)")


class UserPlan(Contract):
    """POST /api/users/{user_id}/plan 응답."""

    profile: UserProfile
    goal: SavingsGoal
    spending: SpendingAnalysis
    benefits: BenefitSearchResult
    products: ProductComparison
    plan: SavingsPlan
    guardrail: GuardrailResult = Field(description="가드레일 판정 (block 이면 계획 대신 안전 안내)")
    revisions: int = Field(ge=0, le=1, description="가드레일 지적으로 다시 만든 횟수")
    steps: list[StepTiming] = Field(description="단계별 실행 시각 (병렬 구간이 겹쳐 보인다)")
    tool_calls: list[str] = Field(description="호출한 MCP 도구 (호출 순)")
    total_seconds: float


class _Timer:
    def __init__(self):
        self.start = time.perf_counter()
        self.steps: list[StepTiming] = []

    async def __call__[T](self, step: str, work: Awaitable[T]) -> T:
        began = time.perf_counter()
        try:
            return await work
        finally:
            self.steps.append(
                StepTiming(
                    step=step,
                    started_at=round(began - self.start, 2),
                    seconds=round(time.perf_counter() - began, 2),
                )
            )

    @property
    def elapsed(self) -> float:
        return round(time.perf_counter() - self.start, 2)


async def run_plan(
    user_id: str,
    *,
    months: int = DEFAULT_MONTHS,
    goal_amount: int | None = None,
    goal_months: int | None = None,
) -> UserPlan:
    key = f"agents:plan:{user_id}:{months}:{goal_amount}:{goal_months}"
    if cached := cache.get(key):
        return UserPlan.model_validate_json(cached)

    timer = _Timer()
    async with DonOreumTools() as t:
        # 1단계: 데이터 — 서로 독립인 MCP 도구 4개를 동시에
        profile, saved_goal, summary, leaks = await timer(
            "데이터 조회 (MCP 4개 병렬)",
            asyncio.gather(
                t.get_user_profile(user_id),
                t.get_savings_goal(user_id),
                t.get_monthly_spending(user_id, months),
                t.find_leaks(user_id, months),
            ),
        )
        goal = override_goal(saved_goal, goal_amount, goal_months)
        numbers = spending.numbers_only(summary, leaks)

        # 2단계: 지출 설명 ∥ 혜택 탐색 ∥ 상품 비교
        analysis, benefits, comparison = await asyncio.gather(
            timer("지출 분석", asyncio.to_thread(spending.explain, profile, summary, leaks)),
            timer("혜택 탐색", search_benefits(t, profile, goal)),
            timer("상품 비교", _compare(t, profile, goal, numbers)),
        )
        tool_calls = list(t.calls)

    # 3단계: 플래너
    planner_input = PlannerInput(
        profile=profile, goal=goal, spending=analysis, benefits=benefits, products=comparison
    )
    plan = await timer("플래너", asyncio.to_thread(planner.make_plan, planner_input))

    # 4단계: 가드레일 (문제가 있으면 한 번 고쳐서 다시 검사, 그래도 남으면 block)
    checked = await timer("가드레일", asyncio.to_thread(_guard, planner_input, plan))
    planner_input, plan, guard, revisions = await _revise_if_needed(
        timer, summary, leaks, planner_input, plan, checked
    )
    analysis, comparison = planner_input.spending, planner_input.products

    result = UserPlan(
        profile=profile,
        goal=goal,
        spending=analysis,
        benefits=benefits,
        products=comparison,
        plan=plan,
        guardrail=guard,
        revisions=revisions,
        steps=sorted(timer.steps, key=lambda s: s.started_at),
        tool_calls=tool_calls,
        total_seconds=timer.elapsed,
    )
    # Gemini 가 실패해 템플릿 문장이 섞인 결과는 캐시하지 않는다
    if (
        guard.verdict == Verdict.PASS
        and analysis.ai_explained
        and plan.ai_explained
        and benefits.ai_explained
        and (comparison.ai_explained or not comparison.candidates)
    ):
        cache.set(key, result.model_dump_json(), CACHE_SECONDS)
    return result


async def search_benefits(
    t: DonOreumTools, profile: UserProfile, goal: SavingsGoal
) -> BenefitSearchResult:
    """혜택 탐색: 쿼리 3개로 정책을 동시에 찾고(MCP), 합쳐서 자격을 판정한다."""
    inp = BenefitInput(profile=profile, query=goal.description)
    queries = benefit_agent.search_queries(inp)
    found = await asyncio.gather(*(t.search_policies(q, benefit_agent.TOP_K) for q in queries))
    return await asyncio.to_thread(
        benefit_agent.judge, inp, benefit_agent.merge(*found), " / ".join(queries)
    )


async def _compare(
    t: DonOreumTools, profile: UserProfile, goal: SavingsGoal, numbers: SpendingAnalysis
) -> ProductComparison:
    deposit = products.monthly_deposit(numbers, goal)
    term = products.saving_term(goal.months)
    if deposit <= 0:
        return await asyncio.to_thread(products.compare_products, profile, goal, numbers)
    offers = await t.search_savings(term, deposit, profile.age, products.SEARCH_LIMIT)
    structured = await t.get_saving_conditions([o.product_code for o in offers])
    return await asyncio.to_thread(
        products.rank, profile, numbers, offers, deposit, term, structured
    )


def _guard(planner_input: PlannerInput, plan: SavingsPlan) -> GuardrailResult:
    return guardrail.check(GuardrailInput(planner_input=planner_input, plan=plan))


async def _revise_if_needed(
    timer: _Timer,
    summary: SpendingSummary,
    leaks: list[Leak],
    planner_input: PlannerInput,
    plan: SavingsPlan,
    checked: GuardrailResult,
) -> tuple[PlannerInput, SavingsPlan, GuardrailResult, int]:
    """가드레일 error 를 한 번 고친다.

    - 지출 분석·추천 이유 문장의 문제: 숫자만 쓴 템플릿 문장으로 바꾼다.
    - 실행 계획의 문제: 지적 사항을 붙여 플래너를 다시 돌린다.
    고친 뒤 다시 검사해 error 가 남으면 block.
    """
    errors = [i for i in checked.issues if i.severity == Severity.ERROR]
    if not errors:
        return planner_input, plan, checked, 0

    paths = {i.path for i in errors}
    spending_analysis = planner_input.spending
    if any(p.startswith("spending.") for p in paths):
        spending_analysis = spending.numbers_only(summary, leaks)
    comparison = planner_input.products
    if "products.recommendation_reason" in paths:
        comparison = comparison.model_copy(
            update={"recommendation_reason": products.neutral_reason(comparison)}
        )
    planner_input = planner_input.model_copy(
        update={"spending": spending_analysis, "products": comparison, "revision_feedback": errors}
    )
    if any(p.startswith("plan.") or p == "*" for p in paths):
        plan = await timer("플래너 재작성", asyncio.to_thread(planner.make_plan, planner_input))

    rechecked = await timer("가드레일 재검사", asyncio.to_thread(_guard, planner_input, plan))
    if rechecked.verdict != Verdict.PASS:
        rechecked = rechecked.model_copy(update={"verdict": Verdict.BLOCK})
    return planner_input.model_copy(update={"revision_feedback": []}), plan, rechecked, 1
