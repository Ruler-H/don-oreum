"""우대 조건 충족 판정 (규칙 기반, LLM 없음).

saving_conditions 테이블의 구조화된 조건을 사용자 프로필·거래 데이터와 비교해
"최고 금리"가 아니라 이 사용자가 실제로 받을 수 있는 금리를 계산한다.

판정은 세 가지다.
- True: 데이터로 충족이 확인되거나, 가입할 때 설정만 하면 되는 조건 (자동이체·마케팅 동의 등)
- False: 데이터로 충족하지 못함이 확인된 조건 (급여·카드 실적 미달, 나이 범위 밖)
- None: 데이터로 판단할 수 없는 조건 (신규 고객 여부, 이벤트 등) → 예상 금리에 넣지 않는다
"""

from dataclasses import dataclass

from agents.narration import won
from agents.schemas import (
    ConditionType,
    ExtractedCondition,
    PreferentialCondition,
    SavingConditions,
    SpendingAnalysis,
    UserProfile,
)

# 가입·설정만으로 채울 수 있는 조건
SETUP_ONLY = {
    ConditionType.SAVINGS_AUTO_TRANSFER: "적금 납입을 자동이체로 걸어 두면 충족",
    ConditionType.MARKETING_CONSENT: "가입할 때 마케팅 동의만 하면 충족",
    ConditionType.NON_FACE_TO_FACE: "앱(비대면)으로 가입하면 충족",
    ConditionType.DEPOSIT_KEEPING: "계획대로 매달 넣고 만기까지 유지하면 충족",
}
UNKNOWN = {
    ConditionType.FIRST_CUSTOMER: "이 은행과의 기존 거래 여부를 알 수 없어 확인 필요",
    ConditionType.BANK_PRODUCT: "다른 상품 보유 여부를 알 수 없어 확인 필요",
    ConditionType.EVENT: "이벤트·기간 한정 조건이라 확인 필요",
    ConditionType.OTHER: "조건을 데이터로 판단할 수 없어 확인 필요",
}


@dataclass(frozen=True)
class Judgement:
    achievable: bool | None
    note: str
    requires_switch: bool = False  # 급여 계좌·카드·자동이체를 이 은행으로 옮겨야 충족


def judge(
    condition: ExtractedCondition, profile: UserProfile, spending: SpendingAnalysis
) -> Judgement:
    """조건 하나를 사용자 데이터로 판정한다."""
    kind = condition.condition_type
    if kind in SETUP_ONLY:
        return Judgement(True, SETUP_ONLY[kind])
    if kind in UNKNOWN:
        return Judgement(None, UNKNOWN[kind])

    if kind == ConditionType.SALARY_TRANSFER:
        income = spending.monthly_income
        if condition.required_amount and income < condition.required_amount:
            return Judgement(
                False, f"월 급여 {won(income)}이 기준 {won(condition.required_amount)}보다 적음"
            )
        return Judgement(
            True, f"월 급여 {won(income)} 이체 계좌를 이 은행으로 옮기면 충족", requires_switch=True
        )

    if not spending.transactions_known and kind in (
        ConditionType.CARD_USAGE,
        ConditionType.UTILITY_AUTO_DEBIT,
    ):
        return Judgement(None, "거래 내역이 없어 카드 실적·자동이체를 알 수 없어 확인 필요")

    if kind == ConditionType.CARD_USAGE:
        card = spending.monthly_card_spending
        if condition.required_amount is None:
            return Judgement(None, "카드 실적 기준 금액을 알 수 없어 확인 필요")
        if card < condition.required_amount:
            return Judgement(
                False, f"월 카드 사용 {won(card)}이 기준 {won(condition.required_amount)}보다 적음"
            )
        return Judgement(
            True,
            f"지금 카드 사용(월 {won(card)})을 이 은행 카드로 옮기면 충족",
            requires_switch=True,
        )

    if kind == ConditionType.UTILITY_AUTO_DEBIT:
        needed = condition.required_count or 1
        have = spending.auto_debit_count
        if have < needed:
            return Judgement(False, f"자동이체 {have}건으로 기준 {needed}건보다 적음")
        return Judgement(
            True, f"지금 자동이체 {have}건을 이 은행으로 옮기면 충족", requires_switch=True
        )

    if kind == ConditionType.AGE:
        low = condition.min_age if condition.min_age is not None else 0
        high = condition.max_age if condition.max_age is not None else 200
        if low <= profile.age <= high:
            return Judgement(True, f"나이 {profile.age}세로 충족")
        return Judgement(False, f"나이 {profile.age}세로 기준 밖")

    return Judgement(None, "판정 규칙이 없는 조건")


def evaluate(
    saving: SavingConditions | None, profile: UserProfile, spending: SpendingAnalysis
) -> list[PreferentialCondition]:
    """상품의 우대 조건을 모두 판정한다. 구조화 데이터가 없으면 빈 목록."""
    if saving is None:
        return []
    result = []
    for condition in saving.conditions:
        judgement = judge(condition, profile, spending)
        result.append(
            PreferentialCondition(
                condition_type=condition.condition_type,
                text=condition.description,
                rate_bonus=condition.rate_bonus,
                achievable=judgement.achievable,
                requires_switch=judgement.requires_switch,
                note=judgement.note,
            )
        )
    return result


def achievable_bonus(
    saving: SavingConditions | None,
    judged: list[PreferentialCondition],
    *,
    best_path: bool = False,
) -> float:
    """충족 가능한 우대 금리 합.

    공통 조건 합 + 대체 경로(신규/기존 고객 등)의 경로 합.
    사용자가 어느 경로에 해당하는지는 데이터로 알 수 없으므로 기본은 가장 작은 경로 합(보수적),
    best_path=True 면 가장 큰 경로 합 (추출 검증용 최대치).
    중복 적용 불가 그룹은 가장 큰 것 하나만, 마지막에 합계 상한을 적용한다.
    """
    if saving is None:
        return 0.0
    by_path: dict[str | None, list[ExtractedCondition]] = {
        path: [] for path in {c.alternative_path for c in saving.conditions}
    }
    for condition, result in zip(saving.conditions, judged, strict=True):
        if result.achievable is True and condition.rate_bonus:
            by_path[condition.alternative_path].append(condition)
    common = _sum_with_groups(by_path.pop(None, []))
    path_totals = [_sum_with_groups(conds) for conds in by_path.values()]
    pick = max if best_path else min
    total = common + pick(path_totals, default=0.0)
    if saving.max_total_bonus is not None:
        total = min(total, saving.max_total_bonus)
    return round(total, 2)


def _sum_with_groups(conds: list[ExtractedCondition]) -> float:
    """우대 금리 합. 중복 적용 불가 그룹 안에서는 가장 큰 것 하나만."""
    best_by_group: dict[str, float] = {}
    total = 0.0
    for c in conds:
        if c.exclusive_group:
            best_by_group[c.exclusive_group] = max(
                best_by_group.get(c.exclusive_group, 0.0), c.rate_bonus or 0.0
            )
        else:
            total += c.rate_bonus or 0.0
    return total + sum(best_by_group.values())


def max_possible_bonus(saving: SavingConditions) -> float:
    """모든 조건을 채웠을 때 우대 금리 합 (추출 검증용: 공시된 최고-기본 금리 차와 비교)."""
    every = [
        PreferentialCondition(text=c.description, rate_bonus=c.rate_bonus, achievable=True)
        for c in saving.conditions
    ]
    return achievable_bonus(saving, every, best_path=True)
