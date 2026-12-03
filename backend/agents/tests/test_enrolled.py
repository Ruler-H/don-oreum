"""가입 중인 적금을 목표에 포함할 때 목표 시점에 쌓여 있을 돈 (agents.enrolled, quick.goal_of)."""

import asyncio
from datetime import date

import pytest
from pydantic import ValidationError

from agents import enrolled, quick
from agents.calculator import savings_interest
from agents.schemas import EnrolledSaving
from agents.tests.test_orchestrator import (  # noqa: F401 (pytest 픽스처)
    _clear_cache,
    mocked,
)
from agents.tests.test_quick import REQ

TODAY = date(2026, 12, 3)


def saving(name, monthly, start, include=True):
    return EnrolledSaving(
        name=name, monthly_amount=monthly, start_month=start, include_in_goal=include
    )


def test_만기가_목표_뒤인_청년미래적금은_목표_시점까지_낸_원금만():
    # 2026년 7월 가입, 1년 목표: 7~11월 5번 + 목표 기간 12번 = 17번 (만기 36번 전)
    item = enrolled.in_goal(saving("청년미래적금", 500_000, date(2026, 7, 1)), 12, today=TODAY)

    assert (item.paid_months, item.matured) == (17, False)
    assert item.matures_on == date(2029, 7, 1)
    assert (item.principal, item.interest, item.contribution) == (8_500_000, 0, 0)
    assert item.amount == 8_500_000
    assert "만기(2029년 7월)가 목표 시점 뒤라" in item.note
    assert "기여금과 비과세를 받지 못해요" in item.note


def test_만기가_목표_전이면_이자와_정부_기여금까지_만기_수령액():
    item = enrolled.in_goal(saving("청년미래적금", 500_000, date(2026, 7, 1)), 36, today=TODAY)

    assert (item.paid_months, item.matured) == (36, True)
    assert item.principal == 18_000_000
    assert item.interest == savings_interest(500_000, 36, 5.0, "단리")  # 비과세
    assert item.contribution == 1_080_000  # 납입액의 6% (일반형)
    assert item.amount == item.principal + item.interest + item.contribution
    assert "만기 수령액" in item.note


def test_청약통장은_만기가_없어_원금만_넣고_해지하면_청약_자격을_잃는다고_알린다():
    item = enrolled.in_goal(
        saving("청년주택드림청약통장", 100_000, date(2024, 3, 1)), 12, today=TODAY
    )

    assert (item.paid_months, item.matures_on, item.matured) == (45, None, False)
    assert item.amount == 4_500_000
    assert "해지하면 청약 자격과 우대금리" in item.note


def test_이자_규칙을_모르는_상품은_만기여도_원금만():
    item = enrolled.in_goal(saving("청년내일저축계좌", 100_000, date(2025, 1, 1)), 24, today=TODAY)

    assert item.matured is True
    assert (item.paid_months, item.amount, item.interest, item.contribution) == (
        36,
        3_600_000,
        0,
        0,
    )
    assert "원금만" in item.note


def test_목표에_포함하려면_가입_월이_필요하고_미래_월은_안_된다():
    with pytest.raises(ValidationError, match="가입 월"):
        EnrolledSaving(name="청년미래적금", monthly_amount=500_000, include_in_goal=True)
    with pytest.raises(ValidationError, match="이번 달까지만"):
        saving("청년미래적금", 500_000, date(2099, 1, 1))


def test_포함한_적금을_뺀_금액이_새로_모을_목표가_된다():
    # 청년미래적금 월 50만 원 + 청약통장 월 10만 원을 넣고 있는 경우 (1년 목표 2,000만 원)
    future = saving("청년미래적금", 500_000, date(2026, 7, 1))
    housing = saving("청년주택드림청약통장", 100_000, date(2024, 3, 1))
    req = REQ.model_copy(update={"goal_amount": 20_000_000, "enrolled_savings": [future, housing]})

    items = quick.enrolled_in_goal(req)
    goal = quick.goal_of(req)

    included = sum(i.amount for i in items)
    assert goal.target_amount == 20_000_000 - included
    assert "가입 중인 적금" in goal.description
    assert "새로 모을 돈" in quick.goal_notes(req, items)[0]


def test_포함하지_않으면_목표는_그대로():
    req = REQ.model_copy(
        update={"enrolled_savings": [saving("청년미래적금", 500_000, date(2026, 7, 1), False)]}
    )

    assert quick.enrolled_in_goal(req) == []
    assert quick.goal_of(req).target_amount == REQ.goal_amount


def test_적금만으로_목표에_닿으면_새로_모을_돈은_최소_단위():
    req = REQ.model_copy(
        update={
            "goal_amount": 1_000_000,
            "enrolled_savings": [saving("청년주택드림청약통장", 100_000, date(2024, 3, 1))],
        }
    )

    assert quick.goal_of(req).target_amount == 10_000
    assert "목표" in quick.goal_notes(req, quick.enrolled_in_goal(req))[0]


def test_결과에_포함한_적금과_원래_목표를_담는다(mocked):  # noqa: F811
    future = saving("청년미래적금", 500_000, date(2026, 7, 1))
    req = REQ.model_copy(update={"goal_amount": 20_000_000, "enrolled_savings": [future]})

    result = asyncio.run(quick.run_quick(req, use_cache=False))

    [item] = result.enrolled_in_goal
    assert result.goal_amount == 20_000_000
    assert result.goal.target_amount == 20_000_000 - item.amount
    assert any("새로 모을 돈" in a for a in result.assumptions)


def test_지출을_넣은_계획도_새로_모을_돈으로_계산하고_가드레일을_통과한다(mocked):  # noqa: F811
    from agents.schemas import CategoryInput

    future = saving("청년미래적금", 500_000, date(2026, 7, 1))
    req = REQ.model_copy(
        update={
            "monthly_income": 3_000_000,
            "goal_amount": 15_000_000,
            "enrolled_savings": [future],
            "category_spending": [
                CategoryInput(category="주거", monthly_amount=700_000),
                CategoryInput(category="식비", monthly_amount=500_000),
            ],
        }
    )

    result = asyncio.run(quick.run_quick(req))

    [item] = result.enrolled_in_goal
    assert result.plan.goal.target_amount == 15_000_000 - item.amount
    # 가입 중인 적금 납입액은 여전히 저축 여력에서 뺀다 (목표 기간 동안에도 넣는다)
    assert result.spending.savings_capacity == 3_000_000 - 1_200_000 - 500_000
    assert result.guardrail.verdict == "pass"
