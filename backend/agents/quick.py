"""직접 입력 모드: 나이·지역·월 소득·저축 목표로 페르소나와 같은 실행 계획.

부스에서 심사위원이 직접 써 보는 경로다. 지출 정보가 있든 없든 페르소나와 같은 전체 흐름
(지출 분석 ∥ 혜택 ∥ 상품 → 플래너 → 가드레일, orchestrator.build_plan)을 탄다.
1단계 데이터만 BigQuery 대신 아래로 계산한다.

- 거래 내역 파일(transactions): 올린 거래 (agents.statement). 저장·캐시하지 않는다
- 항목별 월 지출(category_spending): 입력한 항목, 새는 돈 대신 줄여 볼 지출
- 지출 정보 없음: 저축 여력 = 월 소득의 절반 (가정, assumed_summary). 새는 돈·탐나는전은 모르고,
  카드 실적·자동이체 우대 조건은 '확인 필요' (예상 금리에 넣지 않음)
"""

import asyncio
import hashlib
from datetime import date
from typing import Literal, Self

from django.core.cache import cache
from pydantic import Field, model_validator

from agents import enrolled, products, statement
from agents.mcp_client import DonOreumTools
from agents.narration import won
from agents.orchestrator import (
    TOOL_AGENT,
    Agent,
    OnEvent,
    StepTiming,
    ToolEvent,
    UserPlan,
    _Timer,
    build_plan,
)
from agents.resilience import PLAN_DEADLINE_SECONDS
from agents.schemas import (
    MAX_STATEMENT_TRANSACTIONS,
    BenefitSearchResult,
    CategoryInput,
    CategorySpending,
    Contract,
    Decision,
    EnrolledInGoal,
    EnrolledSaving,
    FixedCostInput,
    GuardrailResult,
    Handoff,
    Leak,
    LocalCurrencySaving,
    PlanQuestion,
    ProductComparison,
    SavingsGoal,
    SavingsPlan,
    SpendingAnalysis,
    SpendingSummary,
    StatementTx,
    UserProfile,
    statement_bounds,
)
from agents.services import CACHE_SECONDS

GUEST_ID = "guest"
NOT_GIVEN = "입력 안 함"
REGIONS = ("제주시", "서귀포시", "제주 외 지역")
INCOME_SHARE_LIMIT = 0.5  # 월 소득의 절반까지 저축한다고 가정
DEPOSIT_UNIT = 10_000
# 회사 규모·소재지는 회사에 다닐 때만 쓴다 (미취업·학생이 골라 둔 값은 무시)
WORKING = ("정규직", "계약직", "아르바이트", "프리랜서")


class QuickPlanRequest(Contract):
    age: int = Field(ge=15, le=39, description="나이 (만)")
    region: Literal["제주시", "서귀포시", "제주 외 지역"]
    monthly_income: int = Field(ge=0, le=20_000_000, description="월 소득(원, 세후)")
    goal_amount: int = Field(ge=100_000, le=500_000_000, description="목표 금액(원)")
    goal_months: int = Field(ge=1, le=60, description="목표 기간(개월)")
    housing: Literal["월세", "전세", "자가", "본가"] = Field("월세", description="주거 형태")
    marital_status: Literal["미혼", "기혼"] = Field("미혼", description="혼인 여부")
    household_size: int = Field(1, ge=1, le=6, description="가구원 수 (본인 포함)")
    employment_type: (
        Literal["정규직", "계약직", "아르바이트", "프리랜서", "자영업", "학생", "미취업"] | None
    ) = Field(None, description="고용 형태 (입력 안 하면 null)")
    company_size: Literal["중소기업", "중견기업", "대기업", "공공기관"] | None = Field(
        None, description="다니는 회사 규모 (입력 안 하면 null)"
    )
    workplace_region: Literal["제주시", "서귀포시", "제주 외 지역"] | None = Field(
        None, description="회사 소재지 (입력 안 하면 null)"
    )
    transactions: list[StatementTx] | None = Field(
        None,
        max_length=MAX_STATEMENT_TRANSACTIONS,
        description="올린 거래 내역 (POST /api/statements 결과를 그대로). 주면 지출 분석·계획까지",
    )
    period_start: date | None = Field(
        None, description="올린 거래 내역 파일 전체의 기간 (Statement.period_start)"
    )
    period_end: date | None = Field(None, description="Statement.period_end")
    enrolled_savings: list[EnrolledSaving] = Field(
        default_factory=list,
        max_length=4,
        description="이미 가입한 정책 적금·청약 (다시 추천하지 않고, 납입액은 저축 여력에서 뺀다. "
        "include_in_goal 이면 목표 시점에 쌓여 있을 돈을 목표에서 뺀다)",
    )
    other_savings_monthly: int = Field(
        0,
        ge=0,
        le=20_000_000,
        description="정책 적금 말고 이미 넣고 있는 적금·저축 월 합계(원). 저축 여력에서 뺀다",
    )
    fixed_costs: list[FixedCostInput] = Field(
        default_factory=list,
        max_length=3,
        description="거래 내역에 없는 계좌이체 고정비 (월세·관리비, 보험, 그 밖). "
        "transactions 와 함께만. 그 항목 지출로 더한다",
    )
    category_spending: list[CategoryInput] | None = Field(
        None,
        max_length=20,
        description="항목별 한 달 지출. 주면 지출 분석·계획까지 (새는 돈은 모름)",
    )

    @model_validator(mode="after")
    def _one_spending_source(self) -> Self:
        if self.transactions and self.category_spending:
            raise ValueError("거래 내역과 항목별 지출 중 하나만 보낼 수 있습니다")
        if self.fixed_costs and not self.transactions:
            raise ValueError("계좌이체 고정비는 거래 내역 파일과 함께만 보낼 수 있습니다")
        if len({f.category for f in self.fixed_costs}) != len(self.fixed_costs):
            raise ValueError("고정비 항목이 겹칩니다")
        return self

    @property
    def fixed_total(self) -> int:
        return sum(f.monthly_amount for f in self.fixed_costs)

    @property
    def committed(self) -> int:
        """이미 넣고 있는 적금·저축 (정책 적금 + 그 밖의 적금) 월 합계."""
        return sum(e.monthly_amount for e in self.enrolled_savings) + self.other_savings_monthly

    @property
    def bounds(self) -> tuple[date, date] | None:
        return statement_bounds(self.period_start, self.period_end)

    @property
    def spending_source(self) -> Literal["none", "statement", "categories"]:
        if self.transactions:
            return "statement"
        if self.category_spending:
            return "categories"
        return "none"


class QuickPlan(Contract):
    """POST /api/quick-plan 응답.

    페르소나 결과 UserPlan 과 같은 내용 (spending·plan·guardrail 까지). 지출 정보가 없으면
    저축 여력을 가정한 계획이다 (spending.capacity_assumption).
    """

    profile: UserProfile
    goal: SavingsGoal
    monthly_deposit: int = Field(ge=0, description="적금 비교에 쓴 월 납입액")
    assumptions: list[str] = Field(description="직접 입력이라 가정한 것 (화면에 그대로 보여 줌)")
    benefits: BenefitSearchResult
    products: ProductComparison
    steps: list[StepTiming]
    tool_calls: list[str]
    total_seconds: float
    degraded: list[Agent] = Field(default_factory=list)
    source: Literal["live", "cache"] = "live"
    spending_source: Literal["none", "statement", "categories"] = Field(
        "none", description="지출 정보: 없음 / 거래 내역 파일 / 항목별 직접 입력"
    )
    spending: SpendingAnalysis | None = Field(None, description="늘 채운다 (null 은 예전 응답)")
    plan: SavingsPlan | None = Field(None, description="늘 채운다 (null 은 예전 응답)")
    guardrail: GuardrailResult | None = Field(None, description="늘 채운다 (null 은 예전 응답)")
    handoffs: list[Handoff] = Field(
        default_factory=list, description="에이전트 사이에 주고받은 데이터"
    )
    questions: list[PlanQuestion] = Field(
        default_factory=list, description="질문 칩과 답 (UserPlan.questions 와 같다)"
    )
    decisions: list[Decision] = Field(
        default_factory=list, description="오케스트레이터 판단 기록 (UserPlan.decisions 와 같다)"
    )
    revisions: int = Field(0, ge=0, le=1)
    enrolled_in_goal: list[EnrolledInGoal] = Field(
        default_factory=list,
        description="목표에 포함한 가입 중 적금 (goal 은 이 금액을 뺀 '새로 모을 돈')",
    )
    goal_amount: int = Field(
        description="사용자가 넣은 원래 목표 금액 (goal 은 포함한 적금을 뺀 값)"
    )


def profile_of(req: QuickPlanRequest) -> UserProfile:
    """입력값 → 프로필. 거래 내역이 있으면 월세(주거/월세 월평균)·자가용(유류비)도 채운다."""
    region = "제주특별자치도 " + req.region if req.region != "제주 외 지역" else req.region
    return UserProfile(
        user_id=GUEST_ID,
        nickname="직접 입력",
        age=req.age,
        region=region,
        job=NOT_GIVEN,
        employment_type=req.employment_type or NOT_GIVEN,
        monthly_net_income=req.monthly_income,
        pay_day=25,
        housing_type=req.housing,
        marital_status=req.marital_status,
        household_size=req.household_size,
        monthly_rent=_monthly_rent(req),
        has_car=any(t.subcategory == "유류비" for t in req.transactions or []),
        company_size=req.company_size if req.employment_type in WORKING else None,
        workplace_region=req.workplace_region if req.employment_type in WORKING else None,
        enrolled_savings=[e.name for e in req.enrolled_savings],
    )


def _monthly_rent(req: QuickPlanRequest) -> int:
    """월세 월평균: 거래 내역의 월세, 없으면 직접 넣은 월세·관리비 (카드 내역에는 월세가 없다)."""
    if req.housing != "월세" or not req.transactions:
        return 0
    _, _, months = statement.period(req.transactions, req.bounds)
    rent = sum(t.amount for t in req.transactions if t.subcategory == "월세")
    if rent:
        return round(rent / months)
    return next((f.monthly_amount for f in req.fixed_costs if f.category == "주거"), 0)


def check_spending(req: QuickPlanRequest) -> None:
    """지출 정보가 분석할 수 있는지 미리 확인한다 (스트림을 열기 전에 422 로 알리려고).

    거래 기간이 너무 짧거나 길면 statement.StatementError.
    """
    if req.transactions:
        statement.period(req.transactions, req.bounds)


def enrolled_in_goal(req: QuickPlanRequest) -> list[EnrolledInGoal]:
    """목표에 포함하기로 한 가입 중 적금이 목표 시점에 쌓여 있을 돈 (agents.enrolled)."""
    included = [e for e in req.enrolled_savings if e.include_in_goal]
    if not included:
        return []
    profile = profile_of(req)
    return [enrolled.in_goal(e, req.goal_months, profile) for e in included]


def goal_of(req: QuickPlanRequest) -> SavingsGoal:
    """목표. 가입 중인 적금을 포함하면 그 금액을 뺀 '새로 모을 돈'이 목표가 된다
    (계획·적금 비교·요약이 모두 이 금액으로 계산한다. 다 채우면 최소 단위만 남긴다)."""
    base = f"{req.goal_months}개월 안에 {won(req.goal_amount)} 모으기"
    included = sum(i.amount for i in enrolled_in_goal(req))
    if included == 0:
        return SavingsGoal(description=base, target_amount=req.goal_amount, months=req.goal_months)
    return SavingsGoal(
        description=f"{base} 중 새로 모을 돈 (가입 중인 적금 {won(included)} 포함)",
        target_amount=max(req.goal_amount - included, DEPOSIT_UNIT),
        months=req.goal_months,
    )


def goal_notes(req: QuickPlanRequest, items: list[EnrolledInGoal]) -> list[str]:
    if not items:
        return []
    included = sum(i.amount for i in items)
    if included >= req.goal_amount:
        return [
            f"가입 중인 적금이 목표 시점에 {won(included)} 쌓여 목표 {won(req.goal_amount)}에 "
            "닿아요. 새로 모을 돈은 최소 단위로 계산했어요."
        ]
    return [
        f"목표 {won(req.goal_amount)} 중 가입 중인 적금이 목표 시점에 {won(included)} 쌓여 있다고 "
        f"보고, 나머지 {won(req.goal_amount - included)}을 새로 모을 돈으로 계산했어요."
    ]


ASSUMED_CATEGORY = "생활비 (가정)"
FIXED_LABELS = {"주거": "월세·관리비", "보험": "보험", "기타": "그 밖의 고정비"}


def assumption_of(req: QuickPlanRequest) -> str:
    return (
        "월 소득의 절반에서 넣고 있는 적금을 뺀 금액 (가정)"
        if req.committed
        else "월 소득의 절반 (가정)"
    )


def assumed_summary(req: QuickPlanRequest) -> SpendingSummary:
    """지출 정보가 없을 때: 저축 여력 = 월 소득의 절반 (만 원 단위 버림), 나머지는 '생활비 (가정)'.

    이미 넣고 있는 적금 납입액은 '가입 중인 적금'으로 더한다 (같은 돈을 새 적금에 또 넣지 않게).
    """
    half = int(req.monthly_income * INCOME_SHARE_LIMIT) // DEPOSIT_UNIT * DEPOSIT_UNIT
    living = req.monthly_income - half
    today = date.today()
    summary = SpendingSummary(
        user_id=GUEST_ID,
        period_start=today,
        period_end=today,
        months=1,
        monthly_income=req.monthly_income,
        monthly_spending=living,
        savings_capacity=half,
        categories=(
            [CategorySpending(category=ASSUMED_CATEGORY, monthly_amount=living, share=1.0)]
            if living
            else []
        ),
    )
    return statement.with_committed(summary, req.committed)


async def run_quick(
    req: QuickPlanRequest,
    *,
    on_event: OnEvent | None = None,
    on_tool: OnEvent | None = None,
    on_partial: OnEvent | None = None,
    use_cache: bool = True,
) -> QuickPlan:
    """페르소나와 같은 전체 흐름 (지출 분석 ∥ 혜택 ∥ 상품 → 플래너 → 가드레일).

    지출 정보가 없으면 저축 여력을 가정한다 (assumed_summary). 그때만 캐시한다
    (거래 내역·항목별 지출은 개인 정보라 캐시하지 않는다).
    """
    cacheable = use_cache and req.spending_source == "none"
    key = "agents:quick:" + hashlib.sha256(req.model_dump_json().encode()).hexdigest()
    if cacheable and (cached := cache.get(key)):
        return QuickPlan.model_validate_json(cached).model_copy(update={"source": "cache"})
    result = await asyncio.wait_for(
        _run_full(req, on_event=on_event, on_tool=on_tool, on_partial=on_partial),
        PLAN_DEADLINE_SECONDS,
    )
    ok = (
        not result.degraded
        and result.benefits.ai_explained
        and result.guardrail is not None
        and result.guardrail.verdict != "block"
    )
    if cacheable and ok:
        cache.set(key, result.model_dump_json(), CACHE_SECONDS)
    return result


Data = tuple[SpendingSummary, list[Leak], LocalCurrencySaving | None]


def spending_data(req: QuickPlanRequest) -> Data:
    """1단계 데이터: 페르소나의 MCP 도구 3개(월 지출·새는 돈·탐나는전)와 같은 계산."""
    if req.transactions:
        txs = req.transactions
        summary = statement.summarize(
            txs, monthly_income=req.monthly_income, user_id=GUEST_ID, bounds=req.bounds
        )
        return (
            statement.with_committed(statement.with_fixed(summary, req.fixed_costs), req.committed),
            statement.leaks(txs, req.bounds),
            (
                statement.local_saving(txs, bounds=req.bounds)
                if req.region != "제주 외 지역"
                else None
            ),
        )
    if not req.category_spending:
        # 지출 정보 없음: 저축 여력을 가정한다. 새는 돈·줄일 곳·탐나는전은 모른다
        return assumed_summary(req), [], None
    summary = statement.with_committed(
        statement.from_categories(
            req.category_spending or [], monthly_income=req.monthly_income, user_id=GUEST_ID
        ),
        req.committed,
    )
    # 거래 내역이 없어 새는 돈은 못 찾지만, 목표까지 모자란 돈은 입력한 항목에서 줄일 곳을 짚는다
    cuts = statement.suggest_cuts(summary, products.needed_monthly(goal_of(req)))
    # 탐나는전은 줄인 뒤 식비·카페 기준 (같은 화면의 줄이자는 제안과 숫자가 맞게)
    local = statement.local_estimate(summary, cuts) if req.region != "제주 외 지역" else None
    return summary, cuts, local


async def _run_full(
    req: QuickPlanRequest,
    *,
    on_event: OnEvent | None,
    on_tool: OnEvent | None,
    on_partial: OnEvent | None,
) -> QuickPlan:
    """페르소나와 같은 흐름. 1단계 데이터만 넘겨받은 지출(없으면 가정)로 계산한다."""
    profile, goal = profile_of(req), goal_of(req)
    timer = _Timer(on_event)

    def tool_called(tool: str, status, seconds: float | None) -> None:
        if on_tool is not None:
            event = ToolEvent(
                status=status, agent=TOOL_AGENT[tool], tool=tool, at=timer.elapsed, seconds=seconds
            )
            on_tool(event.model_dump(mode="json"))

    async with DonOreumTools(on_call=tool_called) as t:
        summary, leaks, local = await timer("지출 정리", asyncio.to_thread(spending_data, req))
        plan = await build_plan(
            t,
            timer,
            profile,
            goal,
            summary,
            leaks,
            local,
            on_partial=on_partial,
            transactions_known=req.spending_source == "statement",
            capacity_assumption=assumption_of(req) if req.spending_source == "none" else None,
        )
    return _from_plan(req, plan)


def _from_plan(req: QuickPlanRequest, plan: UserPlan) -> QuickPlan:
    spending = plan.spending
    if req.spending_source == "statement":
        basis = [
            f"올린 거래 내역({spending.period_start:%Y.%m.%d}~{spending.period_end:%Y.%m.%d})의 "
            "지출로 계산했어요. 파일과 거래 내역은 저장하지 않아요.",
            f"수입은 월 소득 칸의 {won(req.monthly_income)}을 썼어요 "
            "(통장 내역이면 급여·회사 입금으로 찾은 값을 미리 채워요).",
        ]
        if req.fixed_total:
            items = " · ".join(
                f"{FIXED_LABELS[f.category]} {won(f.monthly_amount)}"
                for f in req.fixed_costs
                if f.monthly_amount
            )
            basis.append(
                f"거래 내역에 없는 계좌이체 고정비 월 {won(req.fixed_total)}({items}, 직접 입력)을 "
                "지출에 더했어요."
            )
        if req.transactions and not all(t.time_known for t in req.transactions):
            basis.append("결제 시각이 없는 거래는 심야 배달·쇼핑을 판정하지 않았어요.")
    elif req.spending_source == "none":
        basis = [
            f"지출 정보가 없어 {assumption_of(req).removesuffix(' (가정)')}을 저축 여력으로 "
            "가정했어요. 거래 내역을 올리면 실제 지출로 계산해요.",
            "거래 내역이 없어 새는 돈 찾기는 하지 않았고, 카드 실적·자동이체 우대 조건은 "
            "'확인 필요'로 두고 예상 금리에 넣지 않았어요.",
        ]
    else:
        basis = [
            "입력한 항목별 한 달 지출로 저축 여력을 계산했어요.",
            "거래 내역이 없어 새는 돈 찾기는 하지 않았고, 카드 실적·자동이체 우대 조건은 "
            "'확인 필요'로 두고 예상 금리에 넣지 않았어요.",
        ]
        if spending.leaks:
            basis.append(
                "목표 기간 안에 모으기에 모자란 만큼, 입력한 항목에서 줄일 금액을 "
                f"항목마다 {statement.CUT_RATIO:.0%} 안에서 제안했어요."
            )
        if spending.local_currency and spending.local_currency.estimated:
            basis.append(
                "탐나는전 적립은 입력한 식비·카페(줄일 곳을 줄인 뒤)를 모두 동네 가맹점에서 "
                "결제할 때의 최대치예요 "
                "(배달·대형마트·프랜차이즈 결제는 적립이 안 돼요)."
            )
    basis.append(
        "재산 정보가 없어 일부 혜택 자격은 '확인 필요'로 나와요."
        if req.employment_type
        else "직업·재산 정보가 없어 일부 혜택 자격은 '확인 필요'로 나와요."
    )
    basis += enrolled_notes(req)
    in_goal = enrolled_in_goal(req)
    basis += goal_notes(req, in_goal)
    return QuickPlan(
        enrolled_in_goal=in_goal,
        goal_amount=req.goal_amount,
        profile=plan.profile,
        goal=plan.goal,
        monthly_deposit=plan.products.monthly_deposit,
        assumptions=basis,
        benefits=plan.benefits,
        products=plan.products,
        steps=plan.steps,
        tool_calls=plan.tool_calls,
        total_seconds=plan.total_seconds,
        degraded=plan.degraded,
        spending_source=req.spending_source,
        spending=spending,
        plan=plan.plan,
        guardrail=plan.guardrail,
        revisions=plan.revisions,
        handoffs=plan.handoffs,
        questions=plan.questions,
        decisions=plan.decisions,
    )


def enrolled_notes(req: QuickPlanRequest) -> list[str]:
    """이미 가입한 정책 적금·그 밖의 적금을 어떻게 다뤘는지."""
    notes = []
    if req.enrolled_savings:
        names = "·".join(e.name for e in req.enrolled_savings)
        notes.append(f"이미 가입한 {names}은 다시 추천하지 않았어요.")
    if req.committed > 0:
        notes.append(
            f"이미 넣고 있는 적금·저축 월 {won(req.committed)}은 매달 나가는 돈으로 보고 "
            "저축 여력에서 뺐어요."
        )
    return notes
