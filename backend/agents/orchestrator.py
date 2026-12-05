"""오케스트레이터: MCP 도구 + 병렬 실행으로 "이번 달 실행 계획"을 만든다.

    1단계 데이터 (MCP 도구 5개 병렬)
        get_user_profile ∥ get_savings_goal ∥ get_monthly_spending ∥ find_leaks
        ∥ estimate_local_currency (탐나는전)
    2단계 분석 (병렬)
        지출 분석 설명(Gemini)
        ∥ 혜택 탐색: search_policies 3개(프로필·목표·자산형성) 병렬 → 나이 규칙 → 자격 판정(Gemini)
        ∥ 상품 비교: search_savings → get_saving_conditions (MCP) → 규칙 판정 → 추천 이유(Gemini)
    3단계 플래너 (Gemini 문장, 숫자는 코드)
    4단계 가드레일: 규칙 + Gemini 검사 → 문제 있으면 한 번 고쳐 재검사 → 남으면 block

상품 비교·플래너는 숫자만 필요하므로, 지출 분석의 설명 문장을 기다리지 않고
숫자(spending.numbers_only)로 바로 시작한다.

on_event 를 주면 각 단계가 시작·끝날 때 ProgressEvent 를, on_tool 을 주면 MCP 도구를 부를 때
ToolEvent 를, on_partial 을 주면 2단계 결과(지출·혜택·적금)가 하나 끝날 때마다
PartialResult 를 보낸다
(SSE 진행 표시와 끝난 카드부터 먼저 보여 주기, agents/streaming.py).
parallel=False 는 같은 일을 순서대로 한다 (병렬 효과 측정용, manage.py bench_plan).
"""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any, Literal

from django.conf import settings
from django.core.cache import cache
from pydantic import Field

from agents import benefits as benefit_agent
from agents import (
    decisions,
    guardrail,
    handoffs,
    planner,
    policy_savings,
    products,
    questions,
    spending,
)
from agents.mcp_client import DonOreumTools, ToolNotFound
from agents.schemas import (
    TOP_LEAKS,
    BenefitInput,
    BenefitSearchResult,
    Contract,
    Decision,
    GuardrailInput,
    GuardrailResult,
    Handoff,
    HousingLoanOption,
    Leak,
    LocalCurrencySaving,
    PlannerInput,
    PlanQuestion,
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
from agents.tools import DEFAULT_MONTHS, local_after_cuts

# 단계 이름 → 에이전트 (화면의 오름 단계와 연결하는 키)
STEP_AGENT = {
    "데이터 조회 (MCP 5개 병렬)": "data",
    "데이터 조회 (MCP 5개 순서대로)": "data",
    "지출 정리": "data",  # 직접 입력 모드: 올린 거래 내역·항목별 지출 (agents.quick)
    "지출 분석": "spending",
    "혜택 탐색": "benefits",
    "상품 비교": "products",
    "플래너": "planner",
    "플래너 재작성": "planner",
    "가드레일": "guardrail",
    "가드레일 재검사": "guardrail",
}
Agent = Literal["data", "spending", "benefits", "products", "planner", "guardrail"]

logger = logging.getLogger(__name__)

# 에이전트별 시간 한도(초). 넘기거나 실패하면 그 에이전트만 대체 결과로 바꾸고 나머지는 계속한다.
# 데이터 조회는 대체할 것이 없어 실패가 그대로 올라간다 (resilience.serve_plan 이 스냅샷으로 대체).
# 상품 비교 안에서 추천 이유 문장(Gemini)에 주는 시간 (넘기면 계산값 문장)
PITCH_SECONDS = 8.0
PITCH_GRACE_SECONDS = 1.0  # 플래너가 끝난 뒤 대출보증 시나리오 추천 이유를 더 기다리는 시간
AGENT_TIMEOUTS: dict[str, float] = {
    "data": 15,
    "spending": 20,
    "benefits": 30,  # Gemini 자격 판정이 가끔 20초 가까이 걸린다 (12/2 실측)
    "products": 20,
    "planner": 25,
    # Gemini 문장 검사는 요청마다 5초 한도로 두 번까지 (guardrail.REVIEW_*). 넘기면 규칙 검사만
    "guardrail": 20,
}


class ProgressEvent(Contract):
    """단계가 시작·끝날 때 보내는 진행 알림 (SSE `step` 이벤트)."""

    status: Literal["start", "done", "fallback", "error"] = Field(
        description="fallback: 실패·시간 초과로 대체 결과를 썼다"
    )
    agent: Agent
    step: str
    at: float = Field(description="요청 시작 후 몇 초")
    seconds: float | None = Field(None, description="걸린 시간(초). start 에는 없음")


# MCP 도구 → 그 도구를 부르는 에이전트
TOOL_AGENT: dict[str, str] = {
    "get_user_profile": "data",
    "get_savings_goal": "data",
    "get_monthly_spending": "data",
    "find_leaks": "data",
    "estimate_local_currency": "data",
    "search_policies": "benefits",
    "get_policies": "benefits",
    "search_savings": "products",
    "get_saving_conditions": "products",
    "calculate_savings": "products",
}


class ToolEvent(Contract):
    """에이전트가 MCP 도구를 부를 때 보내는 알림 (SSE `tool` 이벤트)."""

    status: Literal["start", "done", "error"]
    agent: Agent
    tool: str = Field(description="MCP 도구 이름")
    at: float = Field(description="요청 시작 후 몇 초")
    seconds: float | None = Field(None, description="걸린 시간(초). start 에는 없음")


Section = Literal["spending", "benefits", "products"]


class PartialResult(Contract):
    """2단계 결과 하나가 끝났을 때 보내는 중간 결과 (SSE `partial` 이벤트).

    화면이 최종 결과 전에 끝난 카드부터 보여 준다.
    가드레일이 문장을 고치면 최종 결과(result)가 우선한다.
    """

    section: Section
    data: dict[str, Any] = Field(
        description="spending: SpendingAnalysis, benefits: BenefitSearchResult, "
        "products: ProductComparison"
    )


class StepTiming(Contract):
    agent: Agent
    step: str
    started_at: float = Field(description="요청 시작 후 몇 초에 시작했는지")
    seconds: float = Field(description="걸린 시간(초)")
    fallback: bool = Field(False, description="실패·시간 초과로 대체 결과를 썼는지")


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
    degraded: list[Agent] = Field(
        default_factory=list, description="대체 결과를 쓴 에이전트 (실패·시간 초과)"
    )
    handoffs: list[Handoff] = Field(
        default_factory=list, description="에이전트 사이에 주고받은 데이터 (협업 기록)"
    )
    questions: list[PlanQuestion] = Field(
        default_factory=list,
        description="질문 칩과 답 (결과 값으로만 조립, 가드레일 문장·금액 검사 통과분)",
    )
    decisions: list[Decision] = Field(
        default_factory=list,
        description="오케스트레이터가 이번 결과에서 켜고 끈 갈래 (agents.decisions)",
    )
    source: Literal["live", "cache", "snapshot", "demo"] = Field(
        "live",
        description=(
            "live: 이번 요청에서 만듦, cache: 최근 결과, snapshot: 실패·지연 때 대신 보낸 저장본, "
            "demo: 데모 모드 (저장본을 진행 과정과 함께 다시 재생)"
        ),
    )


OnEvent = Callable[[dict[str, Any]], None]


class _Timer:
    def __init__(self, on_event: OnEvent | None = None):
        self.start = time.perf_counter()
        self.steps: list[StepTiming] = []
        self.on_event = on_event

    async def __call__[T](
        self, step: str, work: Awaitable[T], *, fallback: Callable[[], T] | None = None
    ) -> T:
        """work 를 에이전트 시간 한도 안에서 기다린다.

        실패하거나 한도를 넘기면 fallback 결과를 돌려준다 (없으면 예외를 그대로 올린다).
        없는 사용자(ToolNotFound)는 대체하지 않는다.
        """
        agent = STEP_AGENT[step]
        began = time.perf_counter()
        self._emit("start", agent, step, began)
        status = "error"
        try:
            result = await asyncio.wait_for(work, AGENT_TIMEOUTS[agent])
            status = "done"
            return result
        except ToolNotFound:
            raise
        except Exception as exc:
            if fallback is None:
                raise
            logger.warning("%s 실패·시간 초과 → 대체 결과: %r", step, exc)
            status = "fallback"
            return fallback()
        finally:
            seconds = round(time.perf_counter() - began, 2)
            self.steps.append(
                StepTiming(
                    agent=agent,
                    step=step,
                    started_at=round(began - self.start, 2),
                    seconds=seconds,
                    fallback=status == "fallback",
                )
            )
            self._emit(status, agent, step, time.perf_counter(), seconds)

    def _emit(self, status, agent, step, now: float, seconds: float | None = None) -> None:
        if self.on_event is None:
            return
        event = ProgressEvent(
            status=status, agent=agent, step=step, at=round(now - self.start, 2), seconds=seconds
        )
        self.on_event(event.model_dump(mode="json"))

    @property
    def elapsed(self) -> float:
        return round(time.perf_counter() - self.start, 2)


async def run_plan(
    user_id: str,
    *,
    months: int = DEFAULT_MONTHS,
    goal_amount: int | None = None,
    goal_months: int | None = None,
    on_event: OnEvent | None = None,
    on_tool: OnEvent | None = None,
    on_partial: OnEvent | None = None,
    parallel: bool = True,
    use_cache: bool = True,
) -> UserPlan:
    key = f"agents:plan:{user_id}:{months}:{goal_amount}:{goal_months}"
    if use_cache and (cached := cache.get(key)):
        return UserPlan.model_validate_json(cached).model_copy(update={"source": "cache"})

    timer = _Timer(on_event)
    run = _gather if parallel else _one_by_one

    def tool_called(tool: str, status, seconds: float | None) -> None:
        if on_tool is not None:
            event = ToolEvent(
                status=status,
                agent=TOOL_AGENT[tool],
                tool=tool,
                at=timer.elapsed,
                seconds=seconds,
            )
            on_tool(event.model_dump(mode="json"))

    async with DonOreumTools(on_call=tool_called) as t:
        # 1단계: 데이터 — 서로 독립인 MCP 도구 5개를 동시에
        profile, saved_goal, summary, leaks, local = await timer(
            "데이터 조회 (MCP 5개 병렬)" if parallel else "데이터 조회 (MCP 5개 순서대로)",
            run(
                t.get_user_profile(user_id),
                t.get_savings_goal(user_id),
                t.get_monthly_spending(user_id, months),
                t.find_leaks(user_id, months),
                t.estimate_local_currency(user_id, months),
            ),
        )
        goal = override_goal(saved_goal, goal_amount, goal_months)
        result = await build_plan(
            t, timer, profile, goal, summary, leaks, local, run=run, on_partial=on_partial
        )
    # Gemini 가 실패해 템플릿 문장이 섞인 결과는 캐시하지 않는다
    if use_cache and fully_explained(result):
        cache.set(key, result.model_dump_json(), cache_seconds(months, goal_amount, goal_months))
    return result


def cache_seconds(months: int, goal_amount: int | None, goal_months: int | None) -> int:
    """세 사람의 기본 요청은 오래 고정하고, 목표를 바꾼 요청은 평소 캐시 시간."""
    default = goal_amount is None and goal_months is None and months == DEFAULT_MONTHS
    if default:
        return max(settings.PERSONA_PLAN_CACHE_SECONDS, CACHE_SECONDS)
    return CACHE_SECONDS


def fully_explained(result: UserPlan) -> bool:
    """대체 결과·템플릿 문장 없이 가드레일을 통과했는지 (캐시해도 되는 결과)."""
    return (
        not result.degraded
        and result.guardrail.verdict == Verdict.PASS
        and result.spending.ai_explained
        and result.plan.ai_explained
        and result.benefits.ai_explained
        and (result.products.ai_explained or not result.products.candidates)
    )


async def build_plan(
    t: DonOreumTools,
    timer: _Timer,
    profile: UserProfile,
    goal: SavingsGoal,
    summary: SpendingSummary,
    leaks: list[Leak],
    local: LocalCurrencySaving | None,
    *,
    run: Callable[..., Awaitable[list[Any]]] | None = None,
    on_partial: OnEvent | None = None,
    transactions_known: bool = True,
    capacity_assumption: str | None = None,
) -> UserPlan:
    """2~4단계 (지출 분석 ∥ 혜택 ∥ 상품 → 플래너 → 가드레일).

    1단계 데이터는 부르는 쪽이 준다: 페르소나는 MCP 도구(BigQuery),
    직접 입력 모드는 올린 거래 내역이나 항목별 지출 (agents.quick).
    """
    run = run or _gather
    if local is not None and transactions_known:
        # 계획이 줄이자는 새는 돈(TOP 3)과 겹치는 탐나는전 대상 지출은 뺀다
        # (같은 돈을 두 번 세지 않게).
        # 항목별 입력은 statement.local_estimate 가 이미 줄인 뒤 금액으로 계산한다
        local = local_after_cuts(local, leaks[:TOP_LEAKS])
    local_value = local if local is not None and local.monthly_saving > 0 else None
    with_local: dict[str, Any] = {
        "local_currency": local_value,
        "transactions_known": transactions_known,
    }
    if capacity_assumption:
        # 지출 정보 없이 저축 여력을 가정했다: 분석 문장도 '썼다'가 아니라 가정이라고 쓴다
        with_local |= {
            "capacity_assumption": capacity_assumption,
            "summary": spending.assumed_summary(summary, capacity_assumption),
        }
    from_input = not transactions_known  # 항목별 입력: 기간·'줄여 볼 지출' 문구가 다르다
    numbers = spending.numbers_only(summary, leaks, from_input=from_input).model_copy(
        update=with_local
    )
    basis = products.deposit_basis(numbers, goal)

    def partial(section: Section, result: Contract) -> None:
        if on_partial is not None:
            event = PartialResult(section=section, data=result.model_dump(mode="json"))
            on_partial(event.model_dump(mode="json"))

    # 2단계: 지출 분석 ∥ 혜택 탐색 ∥ 상품 비교 (서로의 결과가 필요 없다)
    #   하나가 실패·시간 초과여도 나머지는 그대로 쓰고, 그 하나만 대체 결과로 바꾼다
    #   끝나는 대로 partial 로 먼저 보낸다 (화면이 끝난 카드부터 보여 준다)
    analysis, benefits, comparison = await run(
        _then(
            timer(
                "지출 분석",
                _explain(profile, summary, leaks, with_local),
                fallback=lambda: numbers,  # 숫자는 그대로, 문장만 템플릿
            ),
            lambda r: r,
            lambda r: partial("spending", r),
        ),
        _then(
            timer(
                "혜택 탐색",
                search_benefits(t, profile, goal),
                fallback=lambda: BenefitSearchResult(user_id=profile.user_id, benefits=[]),
            ),
            lambda r: r,
            lambda r: partial("benefits", r),
        ),
        _then(
            timer(
                "상품 비교",
                _compare(t, profile, goal, numbers),
                fallback=lambda: _no_products(numbers, goal),
            ),
            # 월 납입액 근거(저축 여력 + 새는 돈 절감 → 만 원 단위)를 화면에 보여 주려고 붙인다
            lambda r: r.model_copy(update={"deposit_basis": basis}),
            lambda r: partial("products", r),
        ),
    )
    # 보증금 목표를 적금만으로 못 이루고 전세 대출보증 자격이 있으면, '직접 모을 돈'을
    # 목표로 적금을 다시 비교한다 (계획·적금 기간이 대출보증 시나리오와 맞도록)
    plan_goal, housing_loan, comparison = await _with_housing_loan(
        t, profile, goal, analysis, benefits, basis.possible, comparison
    )
    tool_calls = list(t.calls)

    # 혜택(자격)과 상품(추천 적금)이 모두 나와야 정부 기여금 적금을 같은 조건으로 비교할 수 있다
    comparison = policy_savings.attach(comparison, benefits, plan_goal, profile=profile)

    # 3단계: 플래너
    planner_input = PlannerInput(
        profile=profile,
        goal=plan_goal,
        spending=analysis,
        benefits=benefits,
        products=comparison,
        housing_loan=housing_loan,
    )
    plan_work = timer(
        "플래너",
        asyncio.to_thread(planner.make_plan, planner_input),
        fallback=lambda: planner.make_plan(planner_input, use_llm=False),
    )
    if housing_loan is None:
        plan = await plan_work
    else:
        # 대출보증 시나리오로 다시 비교한 적금의 추천 이유(Gemini)는 플래너와 동시에 쓴다
        # (계획은 추천 이유 문장을 쓰지 않는다. 가드레일 전에만 붙어 있으면 된다).
        # 플래너가 끝난 뒤에는 PITCH_GRACE_SECONDS 까지만 기다리고, 늦으면 계산값 문장
        pitch = asyncio.ensure_future(_pitched(profile, comparison))
        plan = await plan_work
        try:
            comparison = await asyncio.wait_for(asyncio.shield(pitch), PITCH_GRACE_SECONDS)
        except TimeoutError:
            pitch.cancel()
            logger.warning("대출보증 시나리오 추천 이유가 플래너보다 늦음 → 계산값 문장")
        planner_input = planner_input.model_copy(update={"products": comparison})

    # 4단계: 가드레일 (문제가 있으면 한 번 고쳐서 다시 검사, 그래도 남으면 block)
    checked = await timer(
        "가드레일",
        asyncio.to_thread(_guard, planner_input, plan),
        fallback=lambda: _rules_only(planner_input, plan),
    )
    planner_input, plan, guard, revisions = await _revise_if_needed(
        timer, summary, leaks, planner_input, plan, checked
    )
    analysis, comparison = planner_input.spending, planner_input.products

    degraded = sorted({s.agent for s in timer.steps if s.fallback})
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
        degraded=degraded,
        handoffs=handoffs.of(profile, analysis, benefits, comparison, plan, guard, degraded),
        questions=questions.of(profile, analysis, benefits, comparison, plan, guard),
        decisions=decisions.of(
            profile,
            analysis,
            benefits,
            comparison,
            plan,
            guard,
            revisions=revisions,
            degraded=degraded,
        ),
    )
    return result


async def _explain(profile, summary, leaks, with_local) -> SpendingAnalysis:
    from_input = not with_local.get("transactions_known", True)
    analysis = await asyncio.to_thread(
        spending.explain, profile, summary, leaks, from_input=from_input
    )
    return analysis.model_copy(update=with_local)


async def _then[T](work: Awaitable[T], update: Callable[[T], T], notify: Callable[[T], None]) -> T:
    """work 가 끝나면 update 로 다듬고 notify 로 알린 뒤 돌려준다."""
    result = update(await work)
    notify(result)
    return result


async def _gather(*works: Awaitable[Any]) -> list[Any]:
    return list(await asyncio.gather(*works))


async def _one_by_one(*works: Awaitable[Any]) -> list[Any]:
    """병렬 효과 측정용: 같은 일을 하나씩 기다린다."""
    return [await w for w in works]


async def search_benefits(
    t: DonOreumTools, profile: UserProfile, goal: SavingsGoal
) -> BenefitSearchResult:
    """혜택 탐색: 쿼리 3개로 정책을 동시에 찾고(MCP), 합쳐서 자격을 판정한다.

    청년미래적금 같은 핵심 전국 사업(benefits.CORE_POLICY_IDS)은 검색 결과와 상관없이
    ID 로 가져와 맨 앞에 넣는다 (검색 순위에 따라 빠지지 않게).
    """
    inp = BenefitInput(profile=profile, query=goal.description)
    queries = benefit_agent.search_queries(inp)
    core, *found = await asyncio.gather(
        t.get_policies(list(benefit_agent.CORE_POLICY_IDS)),
        *(t.search_policies(q, benefit_agent.TOP_K) for q in queries),
    )
    return await asyncio.to_thread(
        benefit_agent.judge, inp, benefit_agent.merge(core, *found), " / ".join(queries)
    )


async def _with_housing_loan(
    t: DonOreumTools,
    profile: UserProfile,
    goal: SavingsGoal,
    numbers: SpendingAnalysis,
    benefits: BenefitSearchResult,
    possible: int,
    comparison: ProductComparison,
) -> tuple[SavingsGoal, HousingLoanOption | None, ProductComparison]:
    """대출보증 시나리오가 있으면 (직접 모을 돈 목표, 시나리오, 그 목표로 다시 비교한 적금).

    다시 비교하다 실패하거나 시간을 넘기면 원래 목표·비교를 그대로 쓴다.
    """
    scenario = planner.housing_loan_goal(goal, benefits, numbers, possible, comparison)
    if scenario is None:
        return goal, None, comparison
    own_goal, loan = scenario
    try:
        own = await asyncio.wait_for(
            _compare(t, profile, own_goal, numbers, pitch=False), AGENT_TIMEOUTS["products"]
        )
    except Exception:
        logger.exception("대출보증 시나리오 적금 비교 실패 → 원래 목표로 계획")
        return goal, None, comparison
    if not own.candidates:
        return goal, None, comparison
    return (
        own_goal,
        loan,
        own.model_copy(update={"deposit_basis": products.deposit_basis(numbers, own_goal)}),
    )


async def _compare(
    t: DonOreumTools,
    profile: UserProfile,
    goal: SavingsGoal,
    numbers: SpendingAnalysis,
    *,
    pitch: bool = True,
) -> ProductComparison:
    deposit = products.monthly_deposit(numbers, goal)
    term = products.saving_term(goal.months)
    if deposit <= 0:
        return await asyncio.to_thread(products.compare_products, profile, goal, numbers)
    offers = await t.search_savings(term, deposit, profile.age, products.SEARCH_LIMIT)
    structured = await t.get_saving_conditions([o.product_code for o in offers])
    comparison = await asyncio.to_thread(
        products.rank, profile, numbers, offers, deposit, term, structured, use_llm=False
    )
    return await _pitched(profile, comparison) if pitch else comparison


async def _pitched(profile: UserProfile, comparison: ProductComparison) -> ProductComparison:
    """추천 이유 문장(Gemini)을 붙인다. 늦어도 계산한 후보·추천은 버리지 않는다 (문장에만 한도)."""
    try:
        return await asyncio.wait_for(
            asyncio.to_thread(products.with_pitch, profile, comparison), PITCH_SECONDS
        )
    except TimeoutError:
        logger.warning("추천 이유 문장 시간 초과 → 계산값 문장")
        return comparison


def _guard(planner_input: PlannerInput, plan: SavingsPlan) -> GuardrailResult:
    return guardrail.check(GuardrailInput(planner_input=planner_input, plan=plan))


def _rules_only(planner_input: PlannerInput, plan: SavingsPlan) -> GuardrailResult:
    """가드레일이 시간 한도를 넘겼을 때: 규칙 검사(금지 표현·숫자 일치 등)는 반드시 하고
    Gemini 검사를 못 했다고 남긴다. 규칙 검사에서 error 가 나오면 평소처럼 고치거나 막는다."""
    return guardrail.rules_only(GuardrailInput(planner_input=planner_input, plan=plan))


def _no_products(numbers: SpendingAnalysis, goal: SavingsGoal) -> ProductComparison:
    """상품 비교 대체: 후보 없이 납입액·기간만 (플래너는 금리 0% 로 계산한다)."""
    return ProductComparison(
        monthly_deposit=max(0, products.monthly_deposit(numbers, goal)),
        term_months=products.saving_term(goal.months),
        candidates=[],
    )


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
    # 점검 기록에 고치기 전·후 문장을 남긴다 (문장 위치의 문제만)
    before = dict(guardrail.user_texts(GuardrailInput(planner_input=planner_input, plan=plan)))
    spending_analysis = planner_input.spending
    if any(p.startswith("spending.") for p in paths):
        spending_analysis = spending.numbers_only(
            summary, leaks, from_input=not planner_input.spending.transactions_known
        ).model_copy(
            update={
                "local_currency": planner_input.spending.local_currency,
                "transactions_known": planner_input.spending.transactions_known,
                "capacity_assumption": planner_input.spending.capacity_assumption,
            }
        )
        if assumption := planner_input.spending.capacity_assumption:
            spending_analysis = spending_analysis.model_copy(
                update={"summary": spending.assumed_summary(summary, assumption)}
            )
    comparison = planner_input.products
    if "products.recommendation_reason" in paths:
        comparison = comparison.model_copy(
            update={"recommendation_reason": products.neutral_reason(comparison)}
        )
    planner_input = planner_input.model_copy(
        update={"spending": spending_analysis, "products": comparison, "revision_feedback": errors}
    )
    if any(p.startswith("plan.") or p == "*" for p in paths):
        retry_input = planner_input
        plan = await timer(
            "플래너 재작성",
            asyncio.to_thread(planner.make_plan, retry_input),
            fallback=lambda: planner.make_plan(retry_input, use_llm=False),
        )

    final_input, final_plan = planner_input, plan
    rechecked = await timer(
        "가드레일 재검사",
        asyncio.to_thread(_guard, final_input, final_plan),
        fallback=lambda: _rules_only(final_input, final_plan),
    )
    if rechecked.verdict != Verdict.PASS:
        rechecked = rechecked.model_copy(update={"verdict": Verdict.BLOCK})
        _log_block(checked, rechecked)
    else:
        # 화면의 점검 기록에 '처음 검사에서 나와 고친 문제'로 남긴다 (고치기 전·후 문장과 함께)
        after = dict(
            guardrail.user_texts(GuardrailInput(planner_input=final_input, plan=final_plan))
        )
        fixed = [
            e.model_copy(update={"before": before.get(e.path), "after": after.get(e.path)})
            for e in errors
        ]
        rechecked = rechecked.model_copy(update={"fixed": fixed})
    return planner_input.model_copy(update={"revision_feedback": []}), plan, rechecked, 1


def _log_block(first: GuardrailResult, final: GuardrailResult) -> None:
    """block 된 이유를 남긴다 (화면은 이유 없이 막기만 한다).

    운영 로그에는 규칙과 위치만 (메시지에 직접 올린 거래의 가맹점·금액이 들어갈 수 있다).
    개발 중(DEBUG)에는 메시지까지.
    """

    def describe(result: GuardrailResult) -> list[str]:
        return [
            f"{i.rule_id}@{i.path}" + (f": {i.message}" if settings.DEBUG else "")
            for i in result.issues
            if i.severity == Severity.ERROR
        ]

    logger.warning("가드레일 block. 처음: %s / 고친 뒤: %s", describe(first), describe(final))
