"""직접 입력 모드: 거래 내역 없이 혜택 탐색 + 적금 추천."""

import asyncio

import pytest
from django.urls import reverse

from agents import quick
from agents.quick import QuickPlanRequest
from agents.tests.test_orchestrator import (  # noqa: F401 (pytest 픽스처)
    _clear_cache,
    mocked,
    parse_sse,
)

REQ = QuickPlanRequest(
    age=27, region="서귀포시", monthly_income=2_400_000, goal_amount=6_000_000, goal_months=12
)


def test_혜택과_적금_두_에이전트만_MCP_로_동시에_돌린다(mocked):  # noqa: F811
    events, tools = [], []

    result = asyncio.run(quick.run_quick(REQ, on_event=events.append, on_tool=tools.append))

    assert {s.agent for s in result.steps} == {"benefits", "products"}
    pairs = [(e["status"], e["agent"]) for e in events]
    assert pairs[:2] == [("start", "benefits"), ("start", "products")]  # 둘 다 먼저 시작
    assert sorted(result.tool_calls) == sorted(
        ["get_policies"] + ["search_policies"] * 3 + ["search_savings", "get_saving_conditions"]
    )
    assert {e["agent"] for e in tools} == {"benefits", "products"}
    for name in ("get_user_profile", "get_monthly_spending", "find_leaks"):
        mocked[name].assert_not_called()  # 거래 내역 도구는 안 쓴다
    assert result.profile.region == "제주특별자치도 서귀포시"
    assert result.benefits.benefits


def test_월_납입액은_목표를_기간으로_나누되_소득의_절반까지(mocked):  # noqa: F811
    result = asyncio.run(quick.run_quick(REQ))
    capped = asyncio.run(
        quick.run_quick(REQ.model_copy(update={"monthly_income": 600_000}), use_cache=False)
    )

    assert result.monthly_deposit == 500_000  # 600만 원 ÷ 12개월
    assert capped.monthly_deposit == 300_000  # 소득 60만 원의 절반
    mocked["search_savings"].assert_any_call(12, 300_000, age=27, limit=50)


def test_거래_내역이_없으면_카드_실적_우대는_확인_필요(mocked):  # noqa: F811
    result = asyncio.run(quick.run_quick(REQ))

    [pick] = [
        c
        for c in result.products.candidates
        if c.product_code == result.products.recommended_product_code
    ]
    card = [p for p in pick.preferential_conditions if p.condition_type == "card_usage"]
    assert card and all(p.achievable is None for p in card)
    assert "확인 필요" in card[0].note
    assert pick.expected_rate < pick.max_rate


def test_추천_이유에_금칙어가_있으면_계산값만_쓴_문장으로(mocked):  # noqa: F811
    from unittest.mock import patch

    from agents.products import ProductPitch

    bad = ProductPitch(
        pitch="{bank} {product}는 무조건 수익 보장이에요. "
        "{deposit} {term} {maturity} {expected_rate}"
    )
    with patch("agents.products.generate_json", return_value=bad):
        result = asyncio.run(quick.run_quick(REQ))

    assert "무조건" not in result.products.recommendation_reason
    assert result.products.recommendation_reason.endswith("받아요.")


def test_같은_입력은_캐시(mocked):  # noqa: F811
    asyncio.run(quick.run_quick(REQ))
    second = asyncio.run(quick.run_quick(REQ))

    assert second.source == "cache"
    assert mocked["search_savings"].call_count == 1


@pytest.mark.django_db
def test_POST_quick_plan(client, mocked):  # noqa: F811
    response = client.post(
        reverse("api-1.0.0:quick-plan"), REQ.model_dump(), content_type="application/json"
    )

    assert response.status_code == 200
    assert response.json()["monthly_deposit"] == 500_000
    assert len(response.json()["assumptions"]) == 3


@pytest.mark.django_db
@pytest.mark.parametrize(
    "bad", [{"age": 45}, {"region": "서울"}, {"goal_months": 0}, {"monthly_income": -1}]
)
def test_POST_quick_plan_입력_검증은_422(client, mocked, bad):  # noqa: F811
    body = REQ.model_dump() | bad

    response = client.post(reverse("api-1.0.0:quick-plan"), body, content_type="application/json")

    assert response.status_code == 422


def test_SSE_quick_plan(client, mocked):  # noqa: F811
    response = client.get(reverse("api-1.0.0:quick-plan-stream"), REQ.model_dump(exclude_none=True))

    events = parse_sse(response.streaming_content)
    assert events[-1][0] == "result"
    assert events[-1][1]["monthly_deposit"] == 500_000
    assert {kind for kind, _ in events[:-1]} == {"step", "tool"}


def test_주거_혼인_가구원_수가_혜택_판정에_쓰인다(mocked):  # noqa: F811
    from unittest.mock import patch

    from agents import policy_rules
    from agents.schemas import BenefitType

    # 신혼부부 대상 정책: 기혼이면 혼인 조건 충족, 남은 조건만 확인 필요
    married_only = policy_rules._Batch(
        policies=[
            policy_rules._Extracted(
                policy_no=1,
                benefit_type=BenefitType.HOUSING,
                marital="married_or_parent",
                other_conditions=["무주택 세대"],
            )
        ]
    )
    req = REQ.model_copy(update={"housing": "전세", "marital_status": "기혼", "household_size": 3})
    with patch.object(policy_rules, "generate_json", return_value=married_only):
        result = asyncio.run(quick.run_quick(req, use_cache=False))

    [benefit] = [b for b in result.benefits.benefits if b.benefit_id == "p1"]
    assert benefit.unmet_conditions == ["무주택 세대 확인 필요"]
    assert (result.profile.housing_type, result.profile.household_size) == ("전세", 3)


def test_고용_형태와_회사_규모_소재지를_넣으면_프로필에_담는다():
    worker = REQ.model_copy(
        update={
            "employment_type": "정규직",
            "company_size": "중소기업",
            "workplace_region": "서귀포시",
        }
    )
    profile = quick.profile_of(worker)
    assert (profile.employment_type, profile.company_size, profile.workplace_region) == (
        "정규직",
        "중소기업",
        "서귀포시",
    )
    # 회사에 다니지 않으면 골라 둔 회사 정보는 쓰지 않는다
    student = quick.profile_of(worker.model_copy(update={"employment_type": "학생"}))
    assert (student.company_size, student.workplace_region) == (None, None)
    # 입력하지 않으면 예전처럼 '입력 안 함'
    assert quick.profile_of(REQ).employment_type == quick.NOT_GIVEN
