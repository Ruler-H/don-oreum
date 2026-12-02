"""직접 입력 모드: 거래 내역 없이 나이·지역·월 소득·저축 목표만으로 혜택 탐색과 적금 추천.

부스에서 심사위원이 직접 써 보는 경로다. 거래 내역이 필요한 지출 분석·플래너는 돌리지 않고,
거래 내역 없이 되는 두 에이전트(혜택 탐색 ∥ 상품 비교)만 MCP 도구로 동시에 돌린다.

- 월 납입액: 목표 금액 ÷ 기간 (만 원 단위 올림), 단 월 소득의 절반을 넘지 않게 (가정)
- 우대 조건: 카드 실적·자동이체는 거래 내역이 없어 '확인 필요' (예상 금리에 넣지 않음)
- 추천 이유 문장: 가드레일 문장 규칙(금칙어·투자상품·개인정보)으로 검사, 걸리면 계산값만 쓴 문장
"""

import asyncio
from datetime import date
from typing import Literal

from django.core.cache import cache
from pydantic import Field

from agents import guardrail, policy_savings, products
from agents.mcp_client import DonOreumTools
from agents.narration import won
from agents.orchestrator import (
    TOOL_AGENT,
    Agent,
    OnEvent,
    StepTiming,
    ToolEvent,
    _compare,
    _no_products,
    _Timer,
    search_benefits,
)
from agents.schemas import (
    BenefitSearchResult,
    Contract,
    ProductComparison,
    SavingsGoal,
    SpendingAnalysis,
    UserProfile,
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


class QuickPlan(Contract):
    """POST /api/quick-plan 응답. 지출 분석·실행 계획 없이 혜택과 적금 추천만."""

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


def profile_of(req: QuickPlanRequest) -> UserProfile:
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
        monthly_rent=0,
        has_car=False,
        company_size=req.company_size if req.employment_type in WORKING else None,
        workplace_region=req.workplace_region if req.employment_type in WORKING else None,
    )


def goal_of(req: QuickPlanRequest) -> SavingsGoal:
    return SavingsGoal(
        description=f"{req.goal_months}개월 안에 {won(req.goal_amount)} 모으기",
        target_amount=req.goal_amount,
        months=req.goal_months,
    )


def numbers_of(req: QuickPlanRequest) -> SpendingAnalysis:
    """거래 내역 대신 쓰는 숫자: 저축 여력 = 월 소득의 절반 (만 원 단위 버림)."""
    capacity = int(req.monthly_income * INCOME_SHARE_LIMIT) // DEPOSIT_UNIT * DEPOSIT_UNIT
    today = date.today()
    return SpendingAnalysis(
        user_id=GUEST_ID,
        period_start=today,
        period_end=today,
        monthly_income=req.monthly_income,
        monthly_spending=req.monthly_income - capacity,
        savings_capacity=capacity,
        category_breakdown=[],
        leaks=[],
        transactions_known=False,
    )


async def run_quick(
    req: QuickPlanRequest,
    *,
    on_event: OnEvent | None = None,
    on_tool: OnEvent | None = None,
    use_cache: bool = True,
) -> QuickPlan:
    key = "agents:quick:" + req.model_dump_json()
    if use_cache and (cached := cache.get(key)):
        return QuickPlan.model_validate_json(cached).model_copy(update={"source": "cache"})

    profile, goal, numbers = profile_of(req), goal_of(req), numbers_of(req)
    timer = _Timer(on_event)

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
        benefits, comparison = await asyncio.gather(
            timer(
                "혜택 탐색",
                search_benefits(t, profile, goal),
                fallback=lambda: BenefitSearchResult(user_id=GUEST_ID, benefits=[]),
            ),
            timer(
                "상품 비교",
                _compare(t, profile, goal, numbers),
                fallback=lambda: _no_products(numbers, goal),
            ),
        )
        tool_calls = list(t.calls)

    basis = products.deposit_basis(numbers, goal)
    comparison = policy_savings.attach(
        _safe_reason(comparison).model_copy(update={"deposit_basis": basis}),
        benefits,
        goal,
        profile=profile,
    )
    deposit = basis.deposit
    result = QuickPlan(
        profile=profile,
        goal=goal,
        monthly_deposit=deposit,
        assumptions=[
            f"월 납입액은 목표 금액을 기간으로 나눈 {won(deposit)}으로 계산했어요 "
            "(월 소득의 절반까지만).",
            "거래 내역이 없어 카드 실적·자동이체 우대 조건은 '확인 필요'로 두고 "
            "예상 금리에 넣지 않았어요.",
            (
                "재산 정보가 없어 일부 혜택 자격은 '확인 필요'로 나와요."
                if req.employment_type
                else "직업·재산 정보가 없어 일부 혜택 자격은 '확인 필요'로 나와요."
            ),
        ],
        benefits=benefits,
        products=comparison,
        steps=sorted(timer.steps, key=lambda s: s.started_at),
        tool_calls=tool_calls,
        total_seconds=timer.elapsed,
        degraded=sorted({s.agent for s in timer.steps if s.fallback}),
    )
    if use_cache and not result.degraded and benefits.ai_explained:
        cache.set(key, result.model_dump_json(), CACHE_SECONDS)
    return result


def _safe_reason(comparison: ProductComparison) -> ProductComparison:
    """추천 이유 문장을 가드레일 문장 규칙으로 검사하고, 걸리면 계산값만 쓴 문장으로."""
    text = [("products.recommendation_reason", comparison.recommendation_reason)]
    if comparison.recommendation_reason and list(guardrail._text_rules(text)):
        return comparison.model_copy(
            update={"recommendation_reason": products.neutral_reason(comparison)}
        )
    return comparison
