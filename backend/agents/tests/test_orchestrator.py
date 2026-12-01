"""MCP 서버·클라이언트와 병렬 오케스트레이터, 실행 계획 API 테스트.

도구 함수(BigQuery)와 Gemini 는 mock 하고, MCP 는 실제 인메모리 서버를 거친다.
"""

import asyncio
import time
from contextlib import ExitStack
from unittest.mock import patch

import pytest
from django.core.cache import cache
from django.urls import reverse

from agents import orchestrator, tools
from agents.benefits import BenefitJudgements
from agents.guardrail import TextFinding, TextReview
from agents.mcp_client import DonOreumTools, ToolNotFound
from agents.schemas import SavingsOffer
from agents.tests.test_api import GOAL
from agents.tests.test_benefits import doc, judgement
from agents.tests.test_planner import narrative
from agents.tests.test_products import PITCH, SAVING_A
from agents.tests.test_spending import GOOD, LEAKS, PROFILE, SUMMARY

OFFER = SavingsOffer(
    fin_co_no="0010001",
    product_code="A",
    bank_name="A은행",
    product_name="A 적금",
    save_term_months=12,
    rate_type="단리",
    base_rate=3.0,
    max_rate=5.0,
    monthly_deposit=600_000,
    max_monthly_limit=1_000_000,
    after_tax_interest_at_base=0,
    after_tax_interest_at_max=0,
)


POLICY = doc("p1", "청년월세 지원")
# 월 금액 0 이면 플래너가 신청 행동으로 넣지 않는다
# (행동 4개 유지, 혜택 행동은 test_planner 에서 검증)
JUDGED = BenefitJudgements(policies=[judgement(1, "needs_check", 0, ["무주택 확인"])])


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def mocked():
    """BigQuery 도구 함수와 Gemini 를 mock. MCP 서버는 이 함수들을 그대로 부른다."""
    with ExitStack() as stack:
        m = {
            name: stack.enter_context(patch.object(tools, name, return_value=value))
            for name, value in {
                "get_user_profile": PROFILE,
                "get_savings_goal": GOAL,
                "get_monthly_spending": SUMMARY,
                "find_leaks": LEAKS,
                "search_savings": [OFFER],
                "get_saving_conditions": {("0010001", "A"): SAVING_A},
                "search_policies": [POLICY],
            }.items()
        }
        m["spending_llm"] = stack.enter_context(
            patch("agents.spending.generate_json", return_value=GOOD)
        )
        stack.enter_context(patch("agents.products.generate_json", return_value=PITCH))
        stack.enter_context(patch("agents.benefits.generate_json", return_value=JUDGED))
        m["planner_llm"] = stack.enter_context(
            patch("agents.planner.generate_json", return_value=narrative(4))
        )
        m["guard_llm"] = stack.enter_context(
            patch("agents.guardrail.generate_json", return_value=TextReview(findings=[]))
        )
        yield m


# ---------------------------------------------------------------------------
# MCP 서버·클라이언트
# ---------------------------------------------------------------------------


def test_MCP_도구_결과를_계약으로_돌려준다(mocked):
    async def main():
        async with DonOreumTools() as t:
            profile = await t.get_user_profile("u001")
            leaks = await t.find_leaks("u001", 3)
            conditions = await t.get_saving_conditions(["A"])
            interest = await t.calculate_savings(500_000, 12, 7.0, "단리")
            return profile, leaks, conditions, interest, t.calls

    profile, leaks, conditions, interest, calls = asyncio.run(main())

    assert profile == PROFILE
    assert leaks == LEAKS
    assert conditions == {("0010001", "A"): SAVING_A}
    assert interest.after_tax_interest == 192_465
    assert calls == ["get_user_profile", "find_leaks", "get_saving_conditions", "calculate_savings"]
    mocked["find_leaks"].assert_called_once_with("u001", 3)


def test_없는_사용자는_ToolNotFound(mocked):
    mocked["get_user_profile"].side_effect = LookupError("사용자를 찾을 수 없습니다: x")

    async def main():
        async with DonOreumTools() as t:
            await t.get_user_profile("x")

    with pytest.raises(ToolNotFound):
        asyncio.run(main())


def test_MCP_서버는_도구_8개를_노출한다():
    from agents.mcp_server import server

    names = {t.name for t in asyncio.run(server.list_tools())}

    assert names == {
        "get_user_profile",
        "get_savings_goal",
        "get_monthly_spending",
        "find_leaks",
        "search_savings",
        "get_saving_conditions",
        "calculate_savings",
        "search_policies",
    }


# ---------------------------------------------------------------------------
# 오케스트레이터
# ---------------------------------------------------------------------------


def test_데이터_수집_후_지출_분석과_상품_비교를_병렬로_돌리고_플래너로_잇는다(mocked):
    result = asyncio.run(orchestrator.run_plan("u001"))

    assert [s.step for s in result.steps][0] == "데이터 조회 (MCP 4개 병렬)"
    assert [s.step for s in result.steps][-2:] == ["플래너", "가드레일"]
    assert result.guardrail.verdict == "pass"
    assert result.revisions == 0
    assert result.guardrail.disclaimers
    assert result.tool_calls[:4] == [
        "get_user_profile",
        "get_savings_goal",
        "get_monthly_spending",
        "find_leaks",
    ]
    assert sorted(result.tool_calls[4:]) == sorted(
        ["search_policies"] * 3 + ["search_savings", "get_saving_conditions"]
    )
    mocked["search_savings"].assert_called_once_with(12, 600_000, age=26, limit=20)
    assert [b.name for b in result.benefits.benefits] == ["청년월세 지원"]
    assert mocked["search_policies"].call_count == 3  # 프로필·목표·자산형성 쿼리
    assert result.products.recommended_product_code == "A"
    assert result.plan.actions[0].ref_id == "A"
    assert result.plan.ai_explained is True


def test_지출_설명을_기다리지_않고_상품_비교를_시작한다(mocked):
    """지출 설명(Gemini)이 느려도 상품 비교가 같은 시각에 시작한다."""

    def slow(*args, **kwargs):
        time.sleep(0.5)
        return GOOD

    mocked["spending_llm"].side_effect = slow

    result = asyncio.run(orchestrator.run_plan("u001"))

    steps = {s.step: s for s in result.steps}
    spending, products = steps["지출 분석"], steps["상품 비교"]
    assert spending.seconds >= 0.5
    assert products.started_at < spending.started_at + spending.seconds  # 구간이 겹친다
    assert steps["플래너"].started_at >= spending.started_at + spending.seconds - 0.01


def test_결과를_캐시하고_템플릿이_섞이면_캐시하지_않는다(mocked):
    asyncio.run(orchestrator.run_plan("u001"))
    asyncio.run(orchestrator.run_plan("u001"))
    assert mocked["get_user_profile"].call_count == 1

    from agents.llm import LLMError

    mocked["planner_llm"].side_effect = LLMError("down")
    asyncio.run(orchestrator.run_plan("u002"))
    asyncio.run(orchestrator.run_plan("u002"))
    assert mocked["get_user_profile"].call_count == 3


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------


def url(user_id="u001"):
    return reverse("api-1.0.0:user-plan", kwargs={"user_id": user_id})


@pytest.mark.django_db
def test_POST_plan_은_본문_없이도_실행_계획을_돌려준다(client, mocked):
    response = client.post(url())

    assert response.status_code == 200
    body = response.json()
    assert body["plan"]["monthly_saving_target"] == 600_000
    assert body["plan"]["actions"][0]["action_type"] == "open_product"
    assert body["total_seconds"] >= 0


@pytest.mark.django_db
def test_POST_plan_은_목표를_본문으로_바꿀_수_있다(client, mocked):
    response = client.post(
        url(), {"goal_amount": 3_600_000, "goal_months": 12}, content_type="application/json"
    )

    assert response.status_code == 200
    assert response.json()["goal"]["target_amount"] == 3_600_000


@pytest.mark.django_db
def test_POST_plan_없는_사용자는_404_잘못된_본문은_422(client, mocked):
    mocked["get_user_profile"].side_effect = LookupError("없음")
    assert client.post(url("x")).status_code == 404

    bad = client.post(url(), {"months": 0}, content_type="application/json")
    assert bad.status_code == 422


# ---------------------------------------------------------------------------
# 가드레일 연결
# ---------------------------------------------------------------------------


def finding(no: int) -> TextReview:
    return TextReview(
        findings=[TextFinding(no=no, investment_advice=True, guarantee=False, reason="투자 권유")]
    )


def test_실행_계획_문장이_걸리면_지적을_붙여_다시_쓰고_통과하면_내보낸다(mocked):
    from agents import guardrail

    # 첫 검사: 계획 요약(마지막 문장)이 투자 권유로 걸림 → 재작성 뒤 재검사는 통과
    def review(prompt, schema, **kwargs):
        first = mocked["guard_llm"].call_count == 1
        return finding(prompt.count('"no"')) if first else TextReview()

    mocked["guard_llm"].side_effect = review

    result = asyncio.run(orchestrator.run_plan("u001"))

    assert result.revisions == 1
    assert result.guardrail.verdict == "pass"
    assert mocked["planner_llm"].call_count == 2
    retry_prompt = mocked["planner_llm"].call_args_list[1].args[0]
    assert "TEXT_ADVICE_LLM" in retry_prompt
    assert [s.step for s in result.steps][-2:] == ["플래너 재작성", "가드레일 재검사"]
    assert guardrail.DISCLAIMERS == result.guardrail.disclaimers


def test_고쳐도_남으면_block_하고_캐시하지_않는다(mocked):
    mocked["guard_llm"].side_effect = lambda prompt, schema, **kw: finding(1)

    first = asyncio.run(orchestrator.run_plan("u001"))
    asyncio.run(orchestrator.run_plan("u001"))

    assert first.guardrail.verdict == "block"
    assert first.revisions == 1
    assert mocked["get_user_profile"].call_count == 2  # block 결과는 캐시하지 않는다


def test_지출_분석_문장이_걸리면_템플릿_문장으로_바꾼다(mocked):
    # 첫 문장(spending.summary)만 걸리게 한다
    def review(prompt, schema, **kwargs):
        return finding(1) if mocked["guard_llm"].call_count == 1 else TextReview()

    mocked["guard_llm"].side_effect = review

    result = asyncio.run(orchestrator.run_plan("u001"))

    assert result.guardrail.verdict == "pass"
    assert result.spending.ai_explained is False
    assert result.spending.summary.startswith("최근 3개월 평균")
    assert mocked["planner_llm"].call_count == 1  # 계획은 문제가 없어 다시 쓰지 않음
