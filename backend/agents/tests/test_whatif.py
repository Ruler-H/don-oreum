"""'만약에' 시뮬레이터 (agents.whatif, POST /api/what-if)."""

from pathlib import Path

import pytest
from django.urls import reverse
from pydantic import ValidationError

from agents import planner, resilience, whatif
from agents.orchestrator import UserPlan
from agents.schemas import WhatIfBase, WhatIfLoan, WhatIfRequest
from agents.tests.test_planner import narrative, planner_input, run

SNAPSHOTS = Path(__file__).resolve().parent.parent / "snapshots"
URL = "api-1.0.0:what-if"


def snapshot(user_id: str) -> UserPlan:
    plan = UserPlan.model_validate_json((SNAPSHOTS / f"{user_id}.json").read_text("utf-8"))
    return resilience.with_what_if(plan)


def base(**update) -> WhatIfBase:
    # 저축 여력 32만, 새는 돈 TOP 3 월 60만 중 계획은 27만 원 줄이기
    # 적금 59만 원 (연 5% 단리 12개월)
    values = dict(
        goal_amount=10_000_000,
        deadline_months=12,
        savings_capacity=320_000,
        leak_total=600_000,
        planned_cut=270_000,
        planned_cut_percent=45,
        planned_deposit=590_000,
        planned_max_deposit=590_000,
        rate=5.0,
        rate_type="단리",
        term_months=12,
        monthly_limit=None,
    )
    return WhatIfBase(**(values | update))


@pytest.mark.parametrize("user_id", ["u001", "u002", "u003"])
def test_슬라이더가_계획_값이면_계획과_같은_개월(user_id):
    plan = snapshot(user_id)
    result = whatif.simulate(WhatIfRequest(base=plan.plan.what_if))

    assert result.months == plan.plan.months_to_goal
    assert result.monthly_deposit == plan.plan.monthly_saving_target


def test_계획을_만들_때_계산_재료를_같이_낸다():
    plan, _ = run(planner_input(), narrative(4))
    b = plan.what_if

    assert b is not None
    assert (b.goal_amount, b.deadline_months, b.planned_deposit) == (10_000_000, 12, 590_000)
    assert whatif.simulate(WhatIfRequest(base=b)).months == plan.months_to_goal == 17


def test_새는_돈을_덜_줄이면_넣을_수_있는_만큼만_넣고_늦어진다():
    result = whatif.simulate(WhatIfRequest(base=base(), cut_percent=0))

    assert (result.cut_amount, result.max_deposit, result.monthly_deposit) == (0, 320_000, 320_000)
    assert result.months == planner._months_to(10_000_000, 320_000, 5.0, "단리", 12)
    assert result.within is False


def test_더_줄인_돈은_그만큼_적금에_더_넣는다():
    # 60만 원의 절반(30만)을 줄이면 계획(27만)보다 3만 원 더 → 적금 62만 원
    result = whatif.simulate(WhatIfRequest(base=base(), cut_percent=50))

    assert (result.cut_amount, result.monthly_deposit, result.max_deposit) == (
        300_000,
        620_000,
        620_000,
    )


def test_적금액은_넣을_수_있는_최대를_넘지_않는다():
    result = whatif.simulate(WhatIfRequest(base=base(), monthly_deposit=2_000_000))

    assert result.monthly_deposit == 590_000


def test_적금_한도를_넘는_돈은_이자_없이_센다():
    capped = whatif.simulate(WhatIfRequest(base=base(monthly_limit=300_000)))
    uncapped = whatif.simulate(WhatIfRequest(base=base()))

    interest_on_limit = planner._saved(300_000, 12, 5.0, "단리", 12) - 300_000 * 12
    assert capped.projected_amount == 590_000 * 12 + interest_on_limit
    assert capped.projected_amount < uncapped.projected_amount


def test_대출_비율을_바꾸면_직접_모을_돈과_개월이_바뀐다():
    loan = base(
        goal_amount=30_000_000,
        deadline_months=24,
        loan=WhatIfLoan(ratio=80, min_ratio=70, max_ratio=90),
    )

    planned = whatif.simulate(WhatIfRequest(base=loan))
    less = whatif.simulate(WhatIfRequest(base=loan, loan_ratio=70))

    assert (planned.loan_amount, planned.target_amount) == (24_000_000, 6_000_000)
    assert (less.loan_amount, less.target_amount) == (21_000_000, 9_000_000)
    assert less.months > planned.months
    assert less.deadline_months == 24


def test_대출_비율은_범위_안에서만_대출_시나리오가_있을_때만():
    loan = base(loan=WhatIfLoan(ratio=80, min_ratio=70, max_ratio=90))
    with pytest.raises(ValidationError, match="70~90%"):
        WhatIfRequest(base=loan, loan_ratio=95)
    with pytest.raises(ValidationError, match="대출보증 시나리오가 없어"):
        WhatIfRequest(base=base(), loan_ratio=80)


def test_예전_스냅샷에도_계산_재료를_채운다():
    raw = UserPlan.model_validate_json((SNAPSHOTS / "u002.json").read_text("utf-8"))
    raw = raw.model_copy(update={"plan": raw.plan.model_copy(update={"what_if": None})})

    filled = resilience.with_what_if(raw).plan.what_if

    assert filled is not None
    assert filled.loan is not None  # 은별: 대출보증 시나리오
    assert filled.goal_amount == raw.plan.loan_option.house_goal.target_amount


def test_POST_what_if(client):
    body = WhatIfRequest(base=base(), cut_percent=0).model_dump()

    response = client.post(reverse(URL), body, content_type="application/json")

    assert response.status_code == 200
    assert response.json()["monthly_deposit"] == 320_000


def test_POST_what_if_입력이_틀리면_422(client):
    body = WhatIfRequest(base=base()).model_dump() | {"cut_percent": 150}

    response = client.post(reverse(URL), body, content_type="application/json")

    assert response.status_code == 422
