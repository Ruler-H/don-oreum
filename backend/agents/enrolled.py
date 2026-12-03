"""이미 가입해 넣고 있는 적금을 목표 금액에 포함할 때 목표 시점에 쌓여 있을 돈.

규칙 (직접 입력 모드, 12/3 결정)
- 만기가 목표 시점 이전: 만기 수령액 (원금 + 이자 + 정부 기여금). 이자·기여금 규칙을 아는
  상품(청년미래적금, agents.policy_savings)만 계산하고, 모르는 상품은 원금만.
- 만기가 목표 시점 이후이거나 만기가 없는 상품(청약통장): 목표 시점까지 낸 원금만.
  만기 전에 찾으면 기여금·비과세를, 청약통장은 해지하면 청약 자격을 잃는다고 함께 알린다.

목표 기간 동안에도 지금처럼 매달 낸다고 본다 (그 납입액은 저축 여력에서 이미 뺐다).
"""

from dataclasses import dataclass
from datetime import date

from agents.calculator import savings_interest
from agents.narration import percent, won
from agents.policy_savings import FUTURE_SAVINGS, maybe_preferred
from agents.schemas import EnrolledInGoal, EnrolledSaving, UserProfile


@dataclass(frozen=True)
class SavingRule:
    term_months: int | None  # None: 만기가 없다 (청약통장)
    early_note: str  # 목표 시점에 만기 전일 때
    known_rate: bool = False  # 이자·기여금을 계산할 수 있는지 (청년미래적금만)


RULES: dict[str, SavingRule] = {
    "청년미래적금": SavingRule(
        FUTURE_SAVINGS.term_months,
        "만기 전에 찾으면 정부 기여금과 비과세를 받지 못해요",
        known_rate=True,
    ),
    "청년도약계좌": SavingRule(60, "만기 전에 찾으면 정부 기여금과 비과세를 받지 못해요"),
    "청년내일저축계좌": SavingRule(36, "만기 전에 찾으면 정부 지원금을 받지 못해요"),
    # 만기가 없고 청약 당첨 때 쓰는 통장. 목표에 쓰려면 해지해야 한다
    # (우대금리 최고 연 4.5%, 국토교통부 청년 주택드림 청약통장 안내)
    "청년주택드림청약통장": SavingRule(
        None, "목표에 쓰려면 해지해야 하고, 해지하면 청약 자격과 우대금리(최고 연 4.5%)를 잃어요"
    ),
}


def months_between(start: date, end: date) -> int:
    return (end.year - start.year) * 12 + end.month - start.month


def add_months(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


def in_goal(
    saving: EnrolledSaving,
    goal_months: int,
    profile: UserProfile | None = None,
    today: date | None = None,
) -> EnrolledInGoal:
    """목표 시점(오늘부터 goal_months 뒤)에 이 적금에 쌓여 있을 돈."""
    assert saving.start_month is not None  # EnrolledSaving 검증이 include_in_goal 에 요구한다
    today = today or date.today()
    start = saving.start_month.replace(day=1)
    rule = RULES[saving.name]
    # 이번 달 납입부터 목표 기간에 넣는다 (새 적금 계획과 같은 기준)
    paid_before = max(0, months_between(start, today))
    paid = paid_before + goal_months
    monthly = saving.monthly_amount
    term = rule.term_months
    matures_on = add_months(start, term) if term else None
    matured = term is not None and paid >= term
    if matured:
        paid = term

    principal = monthly * paid
    interest = contribution = 0
    if matured and rule.known_rate:
        deposit = min(monthly, FUTURE_SAVINGS.monthly_limit)
        interest = savings_interest(
            deposit, paid, FUTURE_SAVINGS.base_rate, FUTURE_SAVINGS.rate_type
        )
        preferred = (
            profile is not None and profile.company_size == "중소기업" and maybe_preferred(profile)
        )
        rate = (
            FUTURE_SAVINGS.preferred_contribution_rate
            if preferred
            else FUTURE_SAVINGS.contribution_rate
        )
        contribution = int(deposit * paid * rate / 100)
        note = (
            f"목표 시점 전에 만기({_month(matures_on)})라 만기 수령액을 넣었어요 "
            f"(기본 금리 {percent(FUTURE_SAVINGS.base_rate)}, 정부 기여금 {rate:g}%, 비과세)."
        )
    elif matured:
        note = (
            f"목표 시점 전에 만기({_month(matures_on)})예요. 이자·정부 지원금은 가입 조건마다 "
            "달라 원금만 넣었어요."
        )
    else:
        when = f"만기({_month(matures_on)})가 목표 시점 뒤라 " if matures_on else ""
        note = f"{when}목표 시점까지 낸 원금만 넣었어요. {rule.early_note}."
    return EnrolledInGoal(
        name=saving.name,
        monthly_amount=monthly,
        start_month=start,
        paid_months=paid,
        matures_on=matures_on,
        matured=matured,
        principal=principal,
        interest=interest,
        contribution=contribution,
        amount=principal + interest + contribution,
        note=note,
    )


def _month(day: date | None) -> str:
    return f"{day.year}년 {day.month}월" if day else ""


def summarize(items: list[EnrolledInGoal]) -> str:
    """'청년미래적금 1,080만 원 · 청년주택드림청약통장 180만 원' (근거·설명용)."""
    return " · ".join(f"{i.name} {won(i.amount)}" for i in items)
