"""결정적 금융 계산. LLM 에 맡기지 않는 숫자는 여기서 만든다."""

from decimal import ROUND_DOWN, Decimal

# 일반과세 15.4% = 이자소득세 14% + 지방소득세(소득세의 10%).
# 은행 원천징수처럼 세목마다 따로 계산하고 10원 미만은 버린다 (국고금관리법 단수 처리).
INCOME_TAX_RATE = Decimal("0.14")
LOCAL_TAX_RATE = Decimal("0.1")
_TEN = Decimal(10)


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


def interest_tax(interest: int) -> int:
    """이자에 붙는 세금 (이자소득세 14% + 지방소득세 1.4%, 세목별 10원 미만 버림)."""
    income = _floor_10(Decimal(interest) * INCOME_TAX_RATE)
    local = _floor_10(income * LOCAL_TAX_RATE)
    return int(income + local)


def after_tax(interest: int) -> int:
    """일반과세(15.4%)를 뗀 세후 이자."""
    return interest - interest_tax(interest)


def _floor_10(amount: Decimal) -> Decimal:
    return (amount / _TEN).quantize(Decimal(1), rounding=ROUND_DOWN) * _TEN
