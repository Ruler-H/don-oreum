"""결정적 금융 계산. LLM 에 맡기지 않는 숫자는 여기서 만든다."""

from decimal import ROUND_DOWN, Decimal

INTEREST_TAX_RATE = Decimal("0.154")  # 이자소득세 14% + 지방소득세 1.4% (일반과세)


def savings_interest(monthly: int, months: int, annual_rate: float, rate_type: str | None) -> int:
    """매월 같은 날 같은 금액을 넣는 적금의 만기 세전 이자(원, 버림).

    - 단리: 회차별 예치 개월 수만큼 단리 → 월납입 × 연이율 × n(n+1)/2 / 12
    - 복리: 월 복리 → Σ 월납입 × ((1 + 연이율/12)^k - 1), k = n…1
    """
    if monthly <= 0 or months <= 0 or annual_rate <= 0:
        return 0
    r = Decimal(str(annual_rate)) / 100
    m = Decimal(monthly)
    if rate_type == "복리":
        monthly_r = r / 12
        interest = sum(m * ((1 + monthly_r) ** k - 1) for k in range(1, months + 1))
    else:
        interest = m * r * Decimal(months * (months + 1)) / 2 / 12
    return int(Decimal(interest).quantize(Decimal(1), rounding=ROUND_DOWN))


def after_tax(interest: int) -> int:
    """일반과세(15.4%)를 뗀 이자. 세금은 원 단위 버림으로 계산한다."""
    tax = (Decimal(interest) * INTEREST_TAX_RATE).quantize(Decimal(1), rounding=ROUND_DOWN)
    return interest - int(tax)
