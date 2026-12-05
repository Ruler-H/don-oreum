"""MCP 서버·클라이언트와 병렬 오케스트레이터, 실행 계획 API 테스트.

도구 함수(BigQuery)와 Gemini 는 mock 하고, MCP 는 실제 인메모리 서버를 거친다.
"""

import asyncio
import json
import time
from contextlib import ExitStack
from unittest.mock import patch

import pytest
from django.core.cache import cache
from django.urls import reverse

from agents import benefits as benefit_agent
from agents import orchestrator, policy_rules, tools
from agents.guardrail import TextFinding, TextReview
from agents.mcp_client import DonOreumTools, ToolNotFound
from agents.schemas import BenefitType, LocalCurrencySaving, SavingsOffer
from agents.tests.test_api import GOAL
from agents.tests.test_benefits import doc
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


NO_LOCAL = LocalCurrencySaving(
    eligible_monthly_spending=0,
    items=[],
    reward_rate=0.1,
    monthly_payment_cap=1_000_000,
    monthly_saving=0,
    policy_note="월 결제 100만 원까지 10% 적립",
    source="테스트",
)

POLICY = doc("p1", "청년월세 지원")
# 월 금액 0 이면 플래너가 신청 행동으로 넣지 않는다
# (행동 4개 유지, 혜택 행동은 test_planner 에서 검증)
# POLICY 는 미리 구조화한 조건이 없어 판정 때 구조화한다 (Gemini 응답)
JUDGED = policy_rules._Batch(
    policies=[
        policy_rules._Extracted(
            policy_no=1, benefit_type=BenefitType.HOUSING, other_conditions=["무주택 확인"]
        )
    ]
)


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
                "get_policies": [],  # 핵심 사업 (기본은 없음, 아래 테스트에서 넣는다)
                # 기본은 대상 지출 없음 (탐나는전 경로는 test_local_currency 에서)
                "estimate_local_currency": NO_LOCAL,
            }.items()
        }
        m["spending_llm"] = stack.enter_context(
            patch("agents.spending.generate_json", return_value=GOOD)
        )
        stack.enter_context(patch("agents.products.generate_json", return_value=PITCH))
        stack.enter_context(patch("agents.policy_rules.generate_json", return_value=JUDGED))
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
    assert interest.after_tax_interest == 192_470
    assert calls == ["get_user_profile", "find_leaks", "get_saving_conditions", "calculate_savings"]
    mocked["find_leaks"].assert_called_once_with("u001", 3)


def test_없는_사용자는_ToolNotFound(mocked):
    mocked["get_user_profile"].side_effect = LookupError("사용자를 찾을 수 없습니다: x")

    async def main():
        async with DonOreumTools() as t:
            await t.get_user_profile("x")

    with pytest.raises(ToolNotFound):
        asyncio.run(main())


def test_MCP_서버는_도구_10개를_노출한다():
    from agents.mcp_server import server

    names = {t.name for t in asyncio.run(server.list_tools())}

    assert names == {
        "get_user_profile",
        "get_savings_goal",
        "get_monthly_spending",
        "find_leaks",
        "estimate_local_currency",
        "search_savings",
        "get_saving_conditions",
        "calculate_savings",
        "search_policies",
        "get_policies",
    }


# ---------------------------------------------------------------------------
# 오케스트레이터
# ---------------------------------------------------------------------------


def test_데이터_수집_후_지출_분석과_상품_비교를_병렬로_돌리고_플래너로_잇는다(mocked):
    result = asyncio.run(orchestrator.run_plan("u001"))

    assert [s.step for s in result.steps][0] == "데이터 조회 (MCP 5개 병렬)"
    assert [s.step for s in result.steps][-2:] == ["플래너", "가드레일"]
    assert result.guardrail.verdict == "pass"
    assert result.revisions == 0
    assert result.guardrail.disclaimers
    assert result.tool_calls[:5] == [
        "get_user_profile",
        "get_savings_goal",
        "get_monthly_spending",
        "find_leaks",
        "estimate_local_currency",
    ]
    assert sorted(result.tool_calls[5:]) == sorted(
        ["get_policies"] + ["search_policies"] * 3 + ["search_savings", "get_saving_conditions"]
    )
    mocked["search_savings"].assert_called_once_with(12, 600_000, age=26, limit=50)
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


def test_핵심_전국_사업은_검색에_없어도_ID_로_가져와_맨_앞에서_판정한다(mocked):
    core = POLICY.model_copy(
        update={"policy_id": "20260605005400113228", "name": "청년미래적금", "distance": 0.0}
    )
    mocked["get_policies"].return_value = [core]

    result = asyncio.run(orchestrator.run_plan("u001", use_cache=False))

    mocked["get_policies"].assert_called_once_with(list(benefit_agent.CORE_POLICY_IDS))
    assert "청년미래적금" in [b.name for b in result.benefits.benefits]
    # 판정 목록 맨 앞에 들어간다 (검색 결과보다 먼저)
    assert benefit_agent.merge([core], [POLICY])[0].name == "청년미래적금"


def test_추천_이유_문장이_늦어도_적금_후보와_추천은_남긴다(mocked):
    def slow(*args, **kwargs):
        time.sleep(0.5)
        return PITCH

    with (
        patch("agents.products.generate_json", side_effect=slow),
        patch.object(orchestrator, "PITCH_SECONDS", 0.1),
    ):
        result = asyncio.run(orchestrator.run_plan("u001", use_cache=False))

    assert "products" not in result.degraded
    assert result.products.recommended_product_code == "A"
    assert result.products.candidates
    assert result.products.ai_explained is False  # 계산값 문장
    assert "만기에" in result.products.recommendation_reason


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
    # 점검 기록: 처음 걸린 문제는 고쳐서 해결됨으로, 재검사 결과는 모두 통과
    assert [(i.rule_id, i.path) for i in result.guardrail.fixed] == [
        ("TEXT_ADVICE_LLM", "plan.summary")
    ]
    # 고치기 전·후 문장을 함께 남긴다 (화면의 '고친 문제')
    [fix] = result.guardrail.fixed
    assert fix.before and fix.after
    assert fix.after == result.plan.summary
    # 협업 기록: 지출 분석 → 적금 비교 … → 가드레일 → 응답
    assert result.handoffs[-1].detail.startswith("규칙 10개 통과 · 고친 문제 1건")
    assert {c.status for c in result.guardrail.checks} == {"pass"}


def test_고쳐도_남으면_block_하고_캐시하지_않는다(mocked):
    mocked["guard_llm"].side_effect = lambda prompt, schema, **kw: finding(1)

    first = asyncio.run(orchestrator.run_plan("u001"))
    asyncio.run(orchestrator.run_plan("u001"))

    assert first.guardrail.verdict == "block"
    assert first.revisions == 1
    assert first.guardrail.fixed == []  # 해결되지 않았다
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


# ---------------------------------------------------------------------------
# 진행 이벤트 · 순차 모드 (병렬 효과 측정)
# ---------------------------------------------------------------------------


def test_단계마다_시작과_끝_이벤트를_보내고_2단계는_모두_시작한_뒤_끝난다(mocked):
    events = []

    def slowly(value):
        def run(*args, **kwargs):
            time.sleep(0.2)  # mock 이 너무 빨라 다른 에이전트가 시작하기 전에 끝나는 일을 막는다
            return value

        return run

    mocked["spending_llm"].side_effect = slowly(GOOD)
    with (
        patch("agents.products.generate_json", side_effect=slowly(PITCH)),
        patch("agents.policy_rules.generate_json", side_effect=slowly(JUDGED)),
    ):
        result = asyncio.run(orchestrator.run_plan("u001", on_event=events.append))

    pairs = [(e["status"], e["agent"]) for e in events]
    assert pairs[:2] == [("start", "data"), ("done", "data")]
    # 지출 분석·혜택 탐색·상품 비교가 하나도 끝나기 전에 셋 다 시작했다 (병렬).
    # 시작 순서는 기계 속도에 따라 바뀔 수 있어 묻지 않는다
    stage2 = {"spending", "benefits", "products"}
    starts = [i for i, (st, a) in enumerate(pairs) if st == "start" and a in stage2]
    first_done = min(i for i, (st, a) in enumerate(pairs) if st == "done" and a in stage2)
    assert len(starts) == 3 and max(starts) < first_done
    assert pairs[-4:] == [
        ("start", "planner"),
        ("done", "planner"),
        ("start", "guardrail"),
        ("done", "guardrail"),
    ]
    done = [e for e in events if e["status"] == "done"]
    assert len(done) == len(result.steps)
    assert all(e["seconds"] is not None for e in done)
    assert [s.agent for s in result.steps][0] == "data"


def test_지출_혜택_적금은_끝나는_대로_중간_결과를_먼저_보낸다(mocked):
    log = []
    result = asyncio.run(
        orchestrator.run_plan(
            "u001",
            on_event=lambda e: log.append(("step", e)),
            on_partial=lambda e: log.append(("partial", e)),
        )
    )

    partials = [e for kind, e in log if kind == "partial"]
    assert sorted(p["section"] for p in partials) == ["benefits", "products", "spending"]
    by_section = {p["section"]: p["data"] for p in partials}
    assert by_section["products"]["deposit_basis"] == result.products.deposit_basis.model_dump(
        mode="json"
    )
    assert by_section["spending"]["savings_capacity"] == result.spending.savings_capacity
    # 플래너가 시작하기 전에 세 카드가 모두 나간다
    planner_start = log.index(next(x for x in log if x[1].get("agent") == "planner"))
    assert all(log.index(("partial", p)) < planner_start for p in partials)


def test_순차_모드는_2단계를_하나씩_기다린다(mocked):
    events = []

    result = asyncio.run(
        orchestrator.run_plan("u001", on_event=events.append, parallel=False, use_cache=False)
    )

    pairs = [(e["status"], e["agent"]) for e in events]
    assert pairs[2:8] == [
        ("start", "spending"),
        ("done", "spending"),
        ("start", "benefits"),
        ("done", "benefits"),
        ("start", "products"),
        ("done", "products"),
    ]
    assert result.steps[0].step == "데이터 조회 (MCP 5개 순서대로)"
    assert result.plan.actions[0].ref_id == "A"  # 결과는 병렬과 같다


def test_use_cache_False_는_캐시를_읽지도_쓰지도_않는다(mocked):
    asyncio.run(orchestrator.run_plan("u001", use_cache=False))
    asyncio.run(orchestrator.run_plan("u001"))

    assert mocked["get_user_profile"].call_count == 2


def test_세_사람_기본_요청은_오래_고정하고_목표를_바꾼_요청은_평소대로(mocked, settings):
    settings.PERSONA_PLAN_CACHE_SECONDS = 43_200
    with patch.object(orchestrator.cache, "set", wraps=orchestrator.cache.set) as cache_set:
        asyncio.run(orchestrator.run_plan("u001"))
        asyncio.run(orchestrator.run_plan("u001", goal_amount=5_000_000))

    assert [c.args[2] for c in cache_set.call_args_list] == [43_200, orchestrator.CACHE_SECONDS]


def test_실패한_단계는_error_이벤트를_보낸다(mocked):
    mocked["get_user_profile"].side_effect = ToolNotFound("없음")
    events = []

    with pytest.raises(ToolNotFound):
        asyncio.run(orchestrator.run_plan("u001", on_event=events.append))

    assert [(e["status"], e["agent"]) for e in events] == [("start", "data"), ("error", "data")]


# ---------------------------------------------------------------------------
# SSE: GET /api/users/{id}/plan/stream
# ---------------------------------------------------------------------------


def parse_sse(chunks) -> list[tuple[str, dict]]:
    text = "".join(c.decode() if isinstance(c, bytes) else c for c in chunks)
    events = []
    for block in text.split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if not line.startswith(":"))
        if "event" in lines:
            events.append((lines["event"], json.loads(lines["data"])))
    return events


def stream_url(user_id="u001"):
    return reverse("api-1.0.0:user-plan-stream", kwargs={"user_id": user_id})


def test_SSE_는_단계_이벤트를_보내고_마지막에_결과를_보낸다(client, mocked):
    response = client.get(stream_url())

    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/event-stream")
    assert response["Cache-Control"] == "no-cache"
    events = parse_sse(response.streaming_content)
    kinds = [kind for kind, _ in events]
    assert kinds[-1] == "result"
    assert set(kinds[:-1]) == {"step", "tool", "partial"}
    steps = [e for kind, e in events if kind == "step"]
    assert steps[0] == {
        "status": "start",
        "agent": "data",
        "step": "데이터 조회 (MCP 5개 병렬)",
        "at": 0.0,
        "seconds": None,
    }
    assert events[-1][1]["plan"]["actions"][0]["ref_id"] == "A"


def test_SSE_없는_사용자는_error_이벤트_404(client, mocked):
    mocked["get_user_profile"].side_effect = ToolNotFound("없음")

    events = parse_sse(client.get(stream_url("u999")).streaming_content)

    assert events[-1] == ("error", {"status": 404, "message": "사용자를 찾을 수 없습니다."})


def test_SSE_캐시된_결과는_단계_없이_바로_결과(client, mocked):
    asyncio.run(orchestrator.run_plan("u001"))

    events = parse_sse(client.get(stream_url()).streaming_content)

    assert [kind for kind, _ in events] == ["result"]


def test_ASGI_용_스트림도_같은_이벤트를_보낸다(mocked):
    from agents import streaming

    async def collect():
        make = streaming.plan_maker("u001", months=3)
        return [chunk async for chunk in streaming.stream_async(make)]

    events = parse_sse(asyncio.run(collect()))

    assert events[-1][0] == "result"
    assert ("step", "data") == (events[0][0], events[0][1]["agent"])


def test_SSE_잘못된_쿼리는_422(client, mocked):
    assert client.get(stream_url(), {"months": 0}).status_code == 422


def test_측정_요약은_중앙값이라_한_번_늦은_호출에_흔들리지_않는다():
    from agents.management.commands.bench_plan import gain, summarize

    rows = [{"mode": "순차", "total": t, "stage2": t / 2} for t in (30, 32, 34)] + [
        {"mode": "병렬", "total": t, "stage2": t / 2} for t in (20, 22, 90)
    ]

    s = summarize(rows)

    assert s["병렬"]["total"] == 22
    assert gain(s["순차"], s["병렬"], "total") == "31% 단축"


def test_에이전트가_부르는_MCP_도구마다_시작과_끝을_알린다(mocked):
    tools_seen = []

    result = asyncio.run(orchestrator.run_plan("u001", on_tool=tools_seen.append))

    done = [(e["agent"], e["tool"]) for e in tools_seen if e["status"] == "done"]
    assert sorted(done) == sorted(
        [
            ("data", "get_user_profile"),
            ("data", "get_savings_goal"),
            ("data", "get_monthly_spending"),
            ("data", "find_leaks"),
            ("data", "estimate_local_currency"),
            ("benefits", "get_policies"),
            ("benefits", "search_policies"),
            ("benefits", "search_policies"),
            ("benefits", "search_policies"),
            ("products", "search_savings"),
            ("products", "get_saving_conditions"),
        ]
    )
    assert len(tools_seen) == 2 * len(result.tool_calls)
    assert all(e["seconds"] is not None for e in tools_seen if e["status"] == "done")


def test_도구가_대상을_못_찾으면_error_알림(mocked):
    mocked["get_user_profile"].side_effect = ToolNotFound("없음")
    tools_seen = []

    with pytest.raises(ToolNotFound):
        asyncio.run(orchestrator.run_plan("u999", on_tool=tools_seen.append))

    assert ("error", "get_user_profile") in [(e["status"], e["tool"]) for e in tools_seen]


def test_SSE_는_MCP_도구_호출도_보낸다(client, mocked):
    events = parse_sse(client.get(stream_url()).streaming_content)

    tools = [e for kind, e in events if kind == "tool"]
    first = {k: tools[0][k] for k in ("agent", "tool", "status")}
    assert first == {"agent": "data", "tool": "get_user_profile", "status": "start"}


def test_mcp_smoke_명령은_도구_10개와_호출을_점검한다(mocked):
    from io import StringIO

    from django.core.management import call_command

    out = StringIO()
    call_command("mcp_smoke", stdout=out)

    assert "MCP 점검 통과: 도구 10개" in out.getvalue()
    assert "get_user_profile(u001)" in out.getvalue()
