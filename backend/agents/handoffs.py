"""에이전트 협업 기록: 에이전트 사이에 주고받은 데이터를 결과에서 한 줄씩 만든다.

새로 계산하지 않고 결과에 이미 있는 계산값만 문장으로 옮긴다 (금액 표기는 narration.won).
저장하지 않은 예전 결과(스냅샷)도 같은 함수로 채울 수 있다 (resilience.backfill).
"""

from collections import Counter
from collections.abc import Collection

from agents.narration import percent, won
from agents.schemas import (
    BenefitSearchResult,
    CheckStatus,
    Eligibility,
    GuardrailResult,
    Handoff,
    ProductComparison,
    SavingsPlan,
    SpendingAnalysis,
    UserProfile,
    Verdict,
)

ELIGIBILITY_LABEL = {
    Eligibility.ELIGIBLE: "받을 수 있음",
    Eligibility.NEEDS_CHECK: "확인 필요",
    Eligibility.INELIGIBLE: "해당 없음",
}


def of(
    profile: UserProfile,
    spending: SpendingAnalysis,
    benefits: BenefitSearchResult,
    products: ProductComparison,
    plan: SavingsPlan,
    guardrail: GuardrailResult,
    degraded: Collection[str] = (),
) -> list[Handoff]:
    def hand(source, target, label, detail) -> Handoff:
        return Handoff(
            source=source, target=target, label=label, detail=detail, fallback=source in degraded
        )

    items: list[Handoff] = []
    if spending.transactions_known:
        s, e = spending.period_start, spending.period_end
        items.append(
            hand(
                "data",
                "spending",
                "거래 내역 집계",
                f"{s.year}년 {s.month}월~{e.month}월 거래 → 월 수입 {won(spending.monthly_income)}"
                f" · 월 지출 {won(spending.monthly_spending)}",
            )
        )
    items.append(
        hand(
            "data",
            "benefits",
            "프로필",
            f"만 {profile.age}세 · {profile.region} · {profile.housing_type}"
            f" · 월 소득 {won(profile.monthly_net_income)}",
        )
    )
    if basis := products.deposit_basis:
        items.append(
            hand(
                "spending",
                "products",
                "저축 여력·줄일 돈",
                f"{basis.capacity_label} {won(basis.savings_capacity)} + 줄일 돈 "
                f"{won(basis.reducible)} → 매달 넣을 돈 {won(basis.deposit)}",
            )
        )
    if leaks := spending.top_leaks:
        items.append(
            hand(
                "spending",
                "planner",
                "새는 돈 TOP 3" if spending.transactions_known else "줄일 곳",
                " · ".join(
                    f"{leak.title or leak.category} {won(leak.reducible_amount)}" for leak in leaks
                ),
            )
        )
    if benefits.benefits:
        counts = Counter(b.eligibility for b in benefits.benefits)
        detail = " · ".join(
            f"{label} {counts[e]}개" for e, label in ELIGIBILITY_LABEL.items() if counts[e]
        )
        if loan := plan.loan_option:
            detail += (
                f" → {loan.name} 자격으로 대출보증 시나리오 "
                f"(보증금 {won(loan.house_goal.target_amount)} 중 {loan.loan_ratio:g}%)"
            )
        items.append(hand("benefits", "planner", "혜택 자격 판정", detail))
    best = next(
        (c for c in products.candidates if c.product_code == products.recommended_product_code),
        None,
    )
    if best:
        detail = (
            f"{best.product_name} {percent(best.expected_rate)} · {best.save_term_months}개월"
            f" 만기 {won(best.expected_maturity_amount)}"
        )
        if (policy := products.policy_option) and policy.extra_amount > 0:
            detail += f" · {policy.name}과 비교하면 {won(policy.extra_amount)} 더"
        items.append(hand("products", "planner", "추천 적금", detail))
    checks = {c.rule_id: c for c in guardrail.checks}
    if checks:
        texts = checks["TEXT_FORBIDDEN"].checked if "TEXT_FORBIDDEN" in checks else 0
        amounts = checks["TEXT_NUMBERS"].checked if "TEXT_NUMBERS" in checks else 0
        items.append(
            hand(
                "planner",
                "guardrail",
                "계획 (검사할 문장·금액)",
                f"문장 {texts}개 · 금액 {amounts}개"
                f" · 할 일 {len(plan.actions)}건 · 매달 {won(plan.monthly_saving_target)}",
            )
        )
    items.append(hand("guardrail", "response", "점검 결과", _verdict(guardrail)))
    return items


def _verdict(g: GuardrailResult) -> str:
    if g.verdict == Verdict.BLOCK:
        return "다시 검사해도 문제가 남아 계획을 내보내지 않음"
    parts = [f"규칙 {len(g.checks)}개 통과" if g.checks else "통과"]
    if g.fixed:
        parts.append(f"고친 문제 {len(g.fixed)}건")
    if any(c.status == CheckStatus.SKIPPED for c in g.checks):
        parts.append("AI 문장 검사는 건너뜀 (규칙 검사는 모두 함)")
    return " · ".join(parts)
