"""오케스트레이터 판단 기록: 이번 결과에서 어떤 갈래를 켜고 껐는지 결과 값으로 만든다.

에이전트 순서는 고정(재현성·숫자 정확성)이지만, 무엇을 할지는 앞 단계 결과를 보고 정한다.
- 지출 정보: 거래 내역 → 새는 돈 찾기 / 항목별 입력 → 줄여 볼 지출 / 없음 → 저축 여력 가정
- 탐나는전: 제주 거주이고 대상 지출(외식·카페·장보기)이 있으면 적립 계산
- 대출 시나리오: 주거 목표에 대출·보증 자격이 맞으면 직접 모을 돈만 다시 계산
- 정책 적금 비교: 정부 기여금 적금 자격이 맞으면 같은 조건 비교
- 월 납입액: 목표에 필요한 돈과 모을 수 있는 돈 중 작은 쪽
- 가드레일: 지적이 있으면 플래너 재작성, 시간 초과 에이전트는 대체 결과
화면은 '에이전트가 주고받은 데이터' 옆에 보여 준다. 숫자 계산·AI 호출은 하지 않는다.
"""

from collections.abc import Collection

from agents.narration import won
from agents.schemas import (
    BenefitSearchResult,
    Decision,
    GuardrailResult,
    ProductComparison,
    SavingsPlan,
    SpendingAnalysis,
    UserProfile,
)

AGENT_NAMES = {
    "data": "데이터 조회",
    "spending": "지출 분석",
    "benefits": "혜택 탐색",
    "products": "상품 비교",
    "planner": "플래너",
    "guardrail": "가드레일",
}


def of(
    profile: UserProfile,
    spending: SpendingAnalysis,
    benefits: BenefitSearchResult,
    products: ProductComparison,
    plan: SavingsPlan,
    guard: GuardrailResult,
    *,
    revisions: int = 0,
    degraded: Collection[str] = (),
) -> list[Decision]:
    return [
        _spending_source(spending),
        _local_currency(profile, spending),
        _loan(plan),
        _policy_saving(products),
        *_deposit(products, plan),
        _revision(guard, revisions),
        _fallback(degraded),
    ]


def _spending_source(s: SpendingAnalysis) -> Decision:
    if s.transactions_known:
        return Decision(
            decision_id="spending_source",
            agent="spending",
            condition="거래 내역이 있음",
            action="심야 배달·잦은 소액 결제·겹치는 구독 같은 새는 돈을 찾음",
            taken=True,
        )
    if s.capacity_assumption:
        return Decision(
            decision_id="spending_source",
            agent="spending",
            condition="지출 정보가 없음",
            action=(
                f"저축 여력을 {s.capacity_assumption.removesuffix(' (가정)')}으로 가정하고 "
                "새는 돈 찾기는 건너뜀"
            ),
            taken=False,
        )
    return Decision(
        decision_id="spending_source",
        agent="spending",
        condition="항목별 한 달 지출만 있음 (거래 하나하나는 모름)",
        action="새는 돈 대신 목표까지 모자란 만큼 줄여 볼 지출을 제안",
        taken=True,
    )


def _local_currency(p: UserProfile, s: SpendingAnalysis) -> Decision:
    local = s.local_currency
    if local is not None and local.monthly_saving > 0:
        return Decision(
            decision_id="local_currency",
            agent="spending",
            condition="제주에 살고 외식·카페 등 탐나는전 대상 지출이 있음",
            action=f"탐나는전으로 결제하면 돌려받는 돈(월 {won(local.monthly_saving)})을 계산",
            taken=True,
        )
    jeju = "제주" in p.region or "서귀포" in p.region
    return Decision(
        decision_id="local_currency",
        agent="spending",
        condition="제주 거주가 아님" if not jeju else "탐나는전 대상 지출이 없음",
        action="탐나는전 적립 계산을 건너뜀",
        taken=False,
    )


def _loan(plan: SavingsPlan) -> Decision:
    loan = plan.loan_option
    if loan is not None:
        return Decision(
            decision_id="loan",
            agent="planner",
            condition=f"목표가 주거 보증금이고 {loan.name} 자격이 맞음",
            action=(
                f"보증금 중 {won(loan.loan_amount)}은 대출로 보고, 직접 모을 "
                f"{won(loan.own_amount)}으로 계획과 적금 기간을 다시 계산"
            ),
            taken=True,
        )
    return Decision(
        decision_id="loan",
        agent="planner",
        condition="대출·보증으로 채울 주거 목표가 아니거나 자격이 맞지 않음",
        action="목표 금액 전체를 직접 모으는 계획만 세움",
        taken=False,
    )


def _policy_saving(products: ProductComparison) -> Decision:
    option = products.policy_option
    if option is not None:
        return Decision(
            decision_id="policy_saving",
            agent="products",
            condition=f"혜택 탐색에서 {option.name} 자격이 맞음",
            action=f"일반 적금과 같은 조건(매달 {won(option.monthly_deposit)})으로 받는 돈을 비교",
            taken=True,
        )
    return Decision(
        decision_id="policy_saving",
        agent="products",
        condition="정부 기여금 적금 자격이 맞지 않음",
        action="일반 적금만 비교",
        taken=False,
    )


def _deposit(products: ProductComparison, plan: SavingsPlan) -> list[Decision]:
    basis = products.deposit_basis
    if basis is None:
        return []
    if basis.limited_by == "goal":
        return [
            Decision(
                decision_id="deposit",
                agent="products",
                condition=f"모을 수 있는 돈이 목표에 필요한 매달 {won(basis.needed)}보다 많음",
                action=f"필요한 만큼인 매달 {won(basis.deposit)}으로 적금을 고름",
                taken=False,
            )
        ]
    return [
        Decision(
            decision_id="deposit",
            agent="products",
            condition=f"모을 수 있는 돈(매달 {won(basis.possible)})이 목표에 필요한 돈보다 적음",
            action=(
                f"모을 수 있는 만큼인 매달 {won(basis.deposit)}으로 적금을 고르고, "
                "플래너가 목표까지 걸리는 기간을 다시 계산"
            ),
            taken=True,
        )
    ]


def _revision(guard: GuardrailResult, revisions: int) -> Decision:
    if revisions:
        return Decision(
            decision_id="revision",
            agent="guardrail",
            condition=f"가드레일이 문장 {len(guard.fixed) or revisions}곳을 지적함",
            action="플래너에게 지적을 돌려보내 다시 쓰게 하고, 다시 점검한 뒤 내보냄",
            taken=True,
        )
    return Decision(
        decision_id="revision",
        agent="guardrail",
        condition="가드레일 규칙에 걸린 문장이 없음",
        action="플래너 재작성 없이 바로 내보냄",
        taken=False,
    )


def _fallback(degraded: Collection[str]) -> Decision:
    if degraded:
        names = "·".join(AGENT_NAMES.get(a, a) for a in sorted(degraded))
        return Decision(
            decision_id="fallback",
            agent=None,
            condition=f"{names}이 시간 안에 끝나지 않음",
            action="그 에이전트만 대체 결과로 바꾸고 나머지 결과는 그대로 씀",
            taken=True,
        )
    return Decision(
        decision_id="fallback",
        agent=None,
        condition="모든 에이전트가 시간 안에 끝남",
        action="대체 결과 없이 그대로 씀",
        taken=False,
    )
