"""정부 기여금 적금(청년미래적금)과 추천 일반 적금을 같은 조건으로 비교한다.

- 청년미래적금은 만기가 36개월로 정해져 있다. 일반 적금 비교표(목표 기간 기준)에 그대로 넣으면
  기간이 달라 비교가 안 되므로, 같은 월 납입액·36개월로 두 상품을 다시 계산한다.
- 상품 조건(기본 금리, 기여금 비율, 월 한도, 모집 일정)은 공고 기준으로 코드에 둔다.
  온통청년 데이터에는 1차 신청 기간만 있고 금리가 없다.
- 숫자는 모두 calculator 로 계산한다 (LLM 에 맡기지 않는다).

근거
- 정책브리핑 2026-09-30 "2차 청년미래적금, 10월 7일부터 가입 신청"
  https://www.korea.kr/news/policyNewsView.do?newsId=148972819
  (3년 고정금리 기본 5% + 우대 최대 2~3%p, 기여금 일반형 6%·우대형 12%, 이자 비과세, 월 50만 원)
- KB Think 청년미래적금 안내 (2026-10-02): 3차 모집은 2027년 정부 예산 확정 뒤 진행 예정,
  일반 중도해지 시 기여금·비과세 없음
"""

from dataclasses import dataclass
from datetime import date

from agents.calculator import after_tax, savings_interest
from agents.narration import percent, product_label, won
from agents.schemas import (
    BenefitSearchResult,
    Eligibility,
    PolicySavingsOption,
    ProductComparison,
    SavingsGoal,
    UserProfile,
)


@dataclass(frozen=True)
class PolicySavings:
    policy_id: str
    name: str
    term_months: int
    monthly_limit: int
    base_rate: float  # 은행 공통 기본 금리 (우대 금리 제외)
    rate_type: str
    contribution_rate: float  # 일반형 기여금 비율 (%)
    preferred_contribution_rate: float  # 우대형 (중소기업 재직 등)
    rounds: tuple[tuple[date, date], ...]  # 신청 기간
    next_round: str
    source_url: str


FUTURE_SAVINGS = PolicySavings(
    policy_id="20260605005400113228",
    name="청년미래적금",
    term_months=36,
    monthly_limit=500_000,
    base_rate=5.0,
    rate_type="단리",
    contribution_rate=6.0,
    preferred_contribution_rate=12.0,
    rounds=(
        (date(2026, 6, 22), date(2026, 7, 3)),
        (date(2026, 10, 7), date(2026, 10, 16)),
    ),
    next_round="3차 모집은 2027년 정부 예산이 확정된 뒤 공고될 예정이에요",
    source_url="https://www.korea.kr/news/policyNewsView.do?newsId=148972819",
)

POLICY_SAVINGS = {FUTURE_SAVINGS.policy_id: FUTURE_SAVINGS}


def is_open(policy: PolicySavings, today: date | None = None) -> bool:
    today = today or date.today()
    return any(start <= today <= end for start, end in policy.rounds)


def application_note(policy_id: str, today: date | None = None) -> str | None:
    """정책 적금이 지금 신청 기간이 아니면 안내 문장 (신청 기간이거나 대상이 아니면 None)."""
    policy = POLICY_SAVINGS.get(policy_id)
    if policy is None or is_open(policy, today):
        return None
    today = today or date.today()
    past = [(s, e) for s, e in policy.rounds if e < today]
    if not past:
        start, _ = policy.rounds[0]
        return f"신청은 {start.year}년 {start.month}월 {start.day}일부터예요."
    n = len(past)
    start, end = past[-1]
    return (
        f"지금은 신청 기간이 아니에요. {n}차 모집({start.year}년 {start.month}월 "
        f"{start.day}~{end.day}일)이 끝났고, {policy.next_round}."
    )


def option(
    benefits: BenefitSearchResult,
    comparison: ProductComparison,
    goal: SavingsGoal,
    today: date | None = None,
    profile: UserProfile | None = None,
) -> PolicySavingsOption | None:
    """자격이 되는 정책 적금이 있으면 추천 적금과 같은 월 납입액·기간으로 비교한다."""
    benefit = next(
        (
            b
            for b in benefits.benefits
            if b.benefit_id in POLICY_SAVINGS and b.eligibility == Eligibility.ELIGIBLE
        ),
        None,
    )
    recommended = next(
        (c for c in comparison.candidates if c.product_code == comparison.recommended_product_code),
        None,
    )
    if benefit is None or recommended is None or comparison.monthly_deposit <= 0:
        return None

    policy = POLICY_SAVINGS[benefit.benefit_id]
    deposit = min(comparison.monthly_deposit, policy.monthly_limit)
    term = policy.term_months
    principal = deposit * term
    interest = savings_interest(deposit, term, policy.base_rate, policy.rate_type)  # 비과세
    # 회사 규모를 '중소기업'으로 알고 나머지 우대형 조건도 맞으면 우대형 기여금으로 바로 계산한다
    # (모르면 일반형으로 계산하고, 중소기업이면 더 받는 기여금을 조건부로 알린다)
    preferred = profile is not None and maybe_preferred(profile)
    applied = preferred and profile is not None and profile.company_size == "중소기업"
    rate = policy.preferred_contribution_rate if applied else policy.contribution_rate
    contribution = int(principal * rate / 100)
    maturity = principal + interest + contribution
    compare_interest = after_tax(
        savings_interest(deposit, term, recommended.expected_rate, recommended.rate_type)
    )
    compare_maturity = principal + compare_interest
    label = product_label(recommended.bank_name, recommended.product_name)

    notes = [
        f"{policy.name}은 기본 금리 {percent(policy.base_rate)} 기준이에요. "
        "은행마다 다른 우대 금리는 빼고 계산했어요.",
        f"{label}은 지금 예상 금리({percent(recommended.expected_rate)})가 "
        f"{term}개월 동안 이어진다고 가정했어요.",
        f"{term}개월을 채워야 기여금과 비과세를 받아요. 일반 중도해지하면 둘 다 받지 못해요.",
    ]
    preferred_extra = (
        int(principal * (policy.preferred_contribution_rate - policy.contribution_rate) / 100)
        if preferred and not applied
        else None
    )
    if not preferred:
        notes.append(
            f"중소기업 재직 청년 등 우대형이면 기여금이 납입액의 "
            f"{policy.preferred_contribution_rate:g}%로 늘어요."
        )
    if comparison.monthly_deposit > policy.monthly_limit:
        notes.append(
            f"매달 {won(policy.monthly_limit)}까지만 넣을 수 있어 "
            f"{won(policy.monthly_limit)} 기준으로 비교했어요."
        )
    if goal.months < term:
        notes.append(
            f"목표 기간({goal.months}개월)보다 길어요. 목표 시점에 꺼내 쓸 돈이라면 "
            "일반 적금이 맞아요."
        )

    open_now = is_open(policy, today)
    return PolicySavingsOption(
        benefit_id=benefit.benefit_id,
        name=policy.name,
        monthly_deposit=deposit,
        monthly_limit=policy.monthly_limit,
        term_months=term,
        base_rate=policy.base_rate,
        contribution_rate=rate,
        preferred_applied=applied,
        preferred_contribution_rate=policy.preferred_contribution_rate,
        interest=interest,
        government_contribution=contribution,
        maturity_amount=maturity,
        compare_product_code=recommended.product_code,
        compare_bank_name=recommended.bank_name,
        compare_product_name=recommended.product_name,
        compare_rate=recommended.expected_rate,
        compare_after_tax_interest=compare_interest,
        compare_maturity_amount=compare_maturity,
        extra_amount=maturity - compare_maturity,
        open_now=open_now,
        application_note=None if open_now else application_note(policy.policy_id, today),
        notes=notes,
        source_url=policy.source_url,
        preferred_extra_contribution=preferred_extra,
        preferred_note=PREFERRED_APPLIED_NOTE if applied else PREFERRED_NOTE if preferred else None,
    )


def attach(
    comparison: ProductComparison,
    benefits: BenefitSearchResult,
    goal: SavingsGoal,
    today: date | None = None,
    profile: UserProfile | None = None,
) -> ProductComparison:
    """상품 비교 결과에 정책 적금 비교를 붙인다 (혜택·상품 결과가 모두 나온 뒤)."""
    return comparison.model_copy(
        update={"policy_option": option(benefits, comparison, goal, today, profile)}
    )


# 우대형(기여금 12%) 중 중소기업 재직자 조건 (KB 상품 공시, 2026-10):
# 개인 소득 3,600만 원 이하 + 가구 중위소득 150% 이하 + 중소기업 재직.
# 회사 규모는 프로필로 알 수 없어 '회사가 중소기업이면'으로 조건부로 보여 준다.
PREFERRED_INCOME_LIMIT = 36_000_000
PREFERRED_MEDIAN_LIMIT = 150
NOT_SME_WORDS = ("공공기관", "공기업", "공무원", "대기업")
PREFERRED_NOTE = (
    "회사가 중소기업이고 개인 소득 3,600만 원·가구 중위소득 150% 이하이면 우대형이에요. "
    "29개월 이상 중소기업에 다녀야 하고, 재직 확인은 가입할 때 해요."
)

PREFERRED_APPLIED_NOTE = (
    "입력한 회사 규모(중소기업)와 소득으로 우대형 기여금을 계산했어요. "
    "중소기업에 29개월 이상 다녀야 하고, 재직 확인은 가입할 때 해요."
)


def maybe_preferred(profile: UserProfile) -> bool:
    """회사가 중소기업이라면 우대형이 될 수 있는지 (회사 규모 말고 나머지 조건은 충족)."""
    from agents.benefits import income_ratio  # 순환 import 방지

    if profile.employment_type not in ("정규직", "계약직"):
        return False
    if profile.company_size is not None and profile.company_size != "중소기업":
        return False
    if any(word in profile.job for word in NOT_SME_WORDS):
        return False
    if profile.monthly_net_income * 12 > PREFERRED_INCOME_LIMIT:
        return False
    ratio = income_ratio(profile)
    return ratio is not None and ratio <= PREFERRED_MEDIAN_LIMIT
