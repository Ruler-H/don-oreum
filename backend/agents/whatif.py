"""'만약에' 시뮬레이터: 슬라이더 값으로 목표까지 걸리는 기간을 다시 계산한다 (LLM·BigQuery 없음).

계획을 만들 때 계산 재료(WhatIfBase)를 같이 내보내고, 화면이 슬라이더 값과 함께 돌려보내면
플래너와 같은 계산(planner._months_to·_saved)으로 개월을 구한다. 슬라이더가 계획 값이면
계획의 months_to_goal 과 같다 (테스트로 묶는다).

가정 (화면에 함께 적는다)
- 금리·적금 기간은 계획의 추천 적금 그대로. 적금 월 한도를 넘는 돈은 이자 없이 원금만.
- 줄이는 비율은 새는 돈 TOP 3 월 지출 합에 곱한다 (항목마다 같은 비율).
- 적금액을 따로 정하지 않으면 계획보다 더 줄인 돈만큼 적금에 더 넣는다 (넣을 수 있는 최대까지).
- 계획은 바뀌지 않는다 (요약 문장·할 일은 가드레일을 통과한 계획 그대로).
"""

from agents.products import DEPOSIT_UNIT
from agents.schemas import (
    HousingLoanOption,
    ProductComparison,
    SavingsGoal,
    SpendingAnalysis,
    WhatIfBase,
    WhatIfLoan,
    WhatIfRequest,
    WhatIfResult,
)

# 대출 비율 슬라이더 범위 (%). 최대는 보증 최대 비율 (planner.HOUSING_LOAN_MAX_RATIO)
LOAN_MIN_RATIO = 70.0


def base_of(
    spending: SpendingAnalysis,
    products: ProductComparison,
    goal: SavingsGoal,
    loan: HousingLoanOption | None,
) -> WhatIfBase:
    """계획을 만든 재료로 '만약에' 계산 재료를 만든다 (planner.make_plan 과 같은 금리·적금액)."""
    from agents import planner  # planner 가 이 모듈을 쓴다

    best = next(
        (c for c in products.candidates if c.product_code == products.recommended_product_code),
        None,
    )
    leak_total = sum(leak.monthly_amount for leak in spending.top_leaks)
    planned_cut = spending.top_reducible_total
    return WhatIfBase(
        goal_amount=loan.house_goal.target_amount if loan else goal.target_amount,
        deadline_months=loan.house_goal.months if loan else goal.months,
        savings_capacity=spending.savings_capacity,
        leak_total=leak_total,
        planned_cut=planned_cut,
        planned_cut_percent=round(planned_cut / leak_total * 100) if leak_total else 0,
        planned_deposit=products.monthly_deposit,
        planned_max_deposit=_max_deposit(spending.savings_capacity, planned_cut),
        rate=best.expected_rate if best else 0.0,
        rate_type=best.rate_type if best else None,
        term_months=best.save_term_months if best else None,
        monthly_limit=best.max_monthly_limit if best else None,
        loan=WhatIfLoan(
            ratio=loan.loan_ratio,
            min_ratio=min(LOAN_MIN_RATIO, loan.loan_ratio),
            max_ratio=max(planner.HOUSING_LOAN_MAX_RATIO, loan.loan_ratio),
        )
        if loan
        else None,
    )


def simulate(req: WhatIfRequest) -> WhatIfResult:
    from agents import planner

    b = req.base
    if req.cut_percent is None:
        cut, percent = b.planned_cut, b.planned_cut_percent
    else:
        cut, percent = b.leak_total * req.cut_percent // 100, req.cut_percent
    max_deposit = _max_deposit(b.savings_capacity, cut)
    if req.monthly_deposit is None:
        # 적금액을 따로 정하지 않으면: 계획보다 더 줄인 돈은 그만큼 적금에 더 넣고,
        # 덜 줄여 여력이 모자라면 넣을 수 있는 만큼만 (계획 값이면 계획의 적금액 그대로)
        extra = max(0, cut - b.planned_cut)
        wanted = (b.planned_deposit + extra) // DEPOSIT_UNIT * DEPOSIT_UNIT
        deposit = min(wanted, max_deposit)
    else:
        deposit = min(req.monthly_deposit, max_deposit)

    loan_ratio = None
    loan_amount = 0
    if b.loan is not None:
        loan_ratio = b.loan.ratio if req.loan_ratio is None else req.loan_ratio
        loan_amount = int(b.goal_amount * loan_ratio / 100) // planner.LOAN_UNIT * planner.LOAN_UNIT
    target = b.goal_amount - loan_amount
    calc = (b.rate, b.rate_type, b.term_months, b.monthly_limit)
    months = planner._months_to(target, deposit, *calc)
    return WhatIfResult(
        cut_percent=percent,
        cut_amount=cut,
        max_deposit=max_deposit,
        monthly_deposit=deposit,
        loan_ratio=loan_ratio,
        loan_amount=loan_amount,
        target_amount=target,
        months=months,
        deadline_months=b.deadline_months,
        within=months is not None and months <= b.deadline_months,
        projected_amount=planner._saved(deposit, b.deadline_months, *calc),
    )


def _max_deposit(capacity: int, cut: int) -> int:
    """매달 넣을 수 있는 최대 금액 (products.deposit_basis 의 possible 과 같은 식, 만 원 단위)."""
    return (max(0, capacity) + cut) // DEPOSIT_UNIT * DEPOSIT_UNIT
