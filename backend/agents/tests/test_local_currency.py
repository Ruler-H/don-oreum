"""탐나는전 절약 계산·정책·플래너 행동·가드레일."""

import asyncio
from datetime import date
from unittest.mock import patch

import pytest

from agents import local_currency, orchestrator, tools
from agents.schemas import ActionType, Leak, LeakType, LocalCurrencyItem, LocalCurrencySaving
from agents.tests.test_orchestrator import (  # noqa: F401 (pytest 픽스처)
    _clear_cache,
    mocked,
)
from agents.tests.test_planner import narrative
from agents.tests.test_spending import LEAKS


@pytest.mark.parametrize(
    ("day", "cap"),
    [
        (date(2026, 11, 30), 1_000_000),
        (date(2026, 12, 7), 2_000_000),
        (date(2027, 1, 1), 1_000_000),
    ],
)
def test_12월에만_결제_한도가_200만_원이다(day, cap):
    policy = local_currency.policy_on(day)

    assert policy.monthly_payment_cap == cap
    assert float(policy.reward_rate) == 0.1


def test_적립액은_한도까지의_결제액에_10퍼센트():
    policy = local_currency.policy_on(date(2026, 11, 1))

    assert local_currency.monthly_reward(182_800, policy) == 18_280
    assert local_currency.monthly_reward(3_000_000, policy) == 100_000  # 한도 100만 원
    assert local_currency.monthly_reward(-5, policy) == 0


def test_대상_지출을_월평균으로_모아_적립액을_계산한다():
    rows = [
        {"subcategory": "외식", "merchant": "노형동 국밥집", "total": 412_200, "excluded": False},
        {"subcategory": "커피", "merchant": "연동 카페", "total": 136_200, "excluded": False},
        {"subcategory": "커피", "merchant": "노형 프랜차이즈 카페", "total": 9, "excluded": True},
        {"subcategory": "장보기", "merchant": "노형 대형마트", "total": 150_000, "excluded": True},
    ]

    saving = tools.local_currency_saving(rows, months=3, today=date(2026, 12, 7))

    assert [(i.subcategory, i.monthly_amount) for i in saving.items] == [
        ("외식", 137_400),
        ("커피", 45_400),
    ]
    assert saving.eligible_monthly_spending == 182_800
    assert saving.monthly_saving == 18_280
    assert saving.monthly_payment_cap == 2_000_000
    assert "12월" in saving.policy_note
    assert saving.included_merchants == ["노형동 국밥집", "연동 카페"]
    assert saving.excluded_merchants == ["노형 대형마트", "노형 프랜차이즈 카페"]
    # 근거 기사 링크 (12월 한도 2배: 제주의소리·뉴스1, 연매출 10억 원 기준: 경향신문)
    hosts = [link.url.host for link in saving.source_links]
    assert hosts == ["www.jejusori.net", "www.news1.kr", "www.khan.co.kr"]


def test_조회는_외식_카페_장보기만_보고_대형마트_프랜차이즈는_뺀_곳으로_표시한다():
    with patch.object(tools, "query", return_value=[]) as query:
        saving = tools.estimate_local_currency("u001", 3, today=date(2026, 12, 7))

    sql, params = query.call_args.args
    assert "REGEXP_CONTAINS(t.merchant, @excluded) AS excluded" in sql
    assert params["subcategories"] == ["외식", "커피", "장보기"]
    assert params["excluded"].startswith("대형마트|하나로마트|프랜차이즈|")
    assert "스타벅스" in params["excluded"].split("|")  # 직접 올린 내역의 실제 브랜드 이름
    assert saving.monthly_saving == 0


def test_계약은_적립액이_계산과_다르면_거부한다():
    with pytest.raises(ValueError):
        LocalCurrencySaving(
            eligible_monthly_spending=100_000,
            items=[],
            reward_rate=0.1,
            monthly_payment_cap=1_000_000,
            monthly_saving=50_000,
            policy_note="x",
            source="x",
        )


LOCAL = LocalCurrencySaving(
    eligible_monthly_spending=182_800,
    items=[],
    reward_rate=0.1,
    monthly_payment_cap=2_000_000,
    monthly_saving=18_280,
    policy_note="12월 한 달 월 결제 200만 원까지 10% 적립 (한도 2배)",
    source="테스트",
)


def test_계획에_탐나는전_결제_행동이_들어가고_가드레일을_통과한다(mocked):  # noqa: F811
    mocked["estimate_local_currency"].return_value = LOCAL
    mocked["planner_llm"].return_value = narrative(5)

    result = asyncio.run(orchestrator.run_plan("u001"))

    assert result.spending.local_currency == LOCAL
    [action] = [a for a in result.plan.actions if a.action_type == ActionType.USE_LOCAL_CURRENCY]
    assert (action.ref_id, action.monthly_impact) == ("tamnajeon", 18_280)
    assert result.guardrail.verdict == "pass"
    assert "estimate_local_currency" in result.tool_calls


def test_대상_지출이_없으면_탐나는전은_비우고_행동도_없다(mocked):  # noqa: F811
    result = asyncio.run(orchestrator.run_plan("u001"))

    assert result.spending.local_currency is None
    assert all(a.action_type != ActionType.USE_LOCAL_CURRENCY for a in result.plan.actions)


# ---------------------------------------------------------------------------
# 새는 돈 줄이기와 겹치는 대상 지출 (같은 카페 결제를 두 번 세지 않게)
# ---------------------------------------------------------------------------

CAFE_LOCAL = LocalCurrencySaving(
    eligible_monthly_spending=178_700,
    items=[
        LocalCurrencyItem(subcategory="외식", monthly_amount=116_667),
        LocalCurrencyItem(subcategory="커피", monthly_amount=62_033),
    ],
    reward_rate=0.1,
    monthly_payment_cap=2_000_000,
    monthly_saving=17_870,
    policy_note="x",
    source="x",
)


def cafe_leak(monthly: int, reducible: int, subcategory: str = "커피") -> Leak:
    return Leak(
        leak_type=LeakType.SMALL_FREQUENT,
        title="잦은 카페 소액 결제",
        category="카페",
        subcategory=subcategory,
        monthly_amount=monthly,
        monthly_count=12,
        reducible_amount=reducible,
        reason="x",
    )


def test_줄이자는_카페_결제가_모두_대상_가맹점이면_그만큼_대상_지출에서_뺀다():
    # 하늘(u003): 잦은 카페 소액 결제 6만 2,033원 = 탐나는전 커피 6만 2,033원
    result = tools.local_after_cuts(CAFE_LOCAL, [cafe_leak(62_033, 18_000)])

    assert result.reduced_by_cuts == 18_000
    assert [(i.subcategory, i.monthly_amount) for i in result.items] == [
        ("외식", 116_667),
        ("커피", 44_033),
    ]
    assert result.eligible_monthly_spending == 160_700
    assert result.monthly_saving == 16_070  # 1만 7,870원에서 줄인 1만 8,000원의 10% 만큼


def test_대상_가맹점이_일부면_비율만큼만_뺀다():
    # 은별(u002): 카페 소액 결제 11만 5,333원 중 탐나는전 대상 커피는 5만 3,067원
    local = CAFE_LOCAL.model_copy(
        update={
            "items": [LocalCurrencyItem(subcategory="커피", monthly_amount=53_067)],
            "eligible_monthly_spending": 53_067,
            "monthly_saving": 5_306,
        }
    )

    result = tools.local_after_cuts(local, [cafe_leak(115_333, 34_000)])

    assert result.reduced_by_cuts == 15_644  # 3만 4,000원 × 5만 3,067 / 11만 5,333
    assert result.eligible_monthly_spending == 53_067 - 15_644


def test_겹치지_않는_새는_돈은_그대로():
    delivery = cafe_leak(335_000, 167_000, subcategory="배달")

    assert tools.local_after_cuts(CAFE_LOCAL, [delivery]) is CAFE_LOCAL
    assert tools.local_after_cuts(CAFE_LOCAL, []) is CAFE_LOCAL


def test_계획의_새는_돈_TOP_3_와_겹치는_적립만_빼고_계획에_쓴다(mocked):  # noqa: F811
    leaks = [*LEAKS[:2], cafe_leak(62_033, 18_000), cafe_leak(62_033, 18_000)]
    mocked["find_leaks"].return_value = leaks
    mocked["estimate_local_currency"].return_value = CAFE_LOCAL
    mocked["planner_llm"].return_value = narrative(5)

    result = asyncio.run(orchestrator.run_plan("u001"))

    local = result.spending.local_currency
    assert local.reduced_by_cuts == 18_000  # 4번째(계획에 없는) 새는 돈은 빼지 않는다
    assert local.monthly_saving == 16_070
    [action] = [a for a in result.plan.actions if a.action_type == ActionType.USE_LOCAL_CURRENCY]
    assert action.monthly_impact == 16_070
    assert result.guardrail.verdict == "pass"
