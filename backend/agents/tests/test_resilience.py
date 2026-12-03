"""시연 안정성: 에이전트별 시간 한도·대체 결과, 실패·지연·block 때 스냅샷."""

import asyncio
import time
from unittest.mock import patch

import pytest
from django.urls import reverse
from google.api_core.exceptions import ServiceUnavailable

from agents import orchestrator, resilience
from agents.mcp_client import ToolCallError, ToolNotFound
from agents.tests.test_orchestrator import (  # noqa: F401 (pytest 픽스처)
    _clear_cache,
    mocked,
    parse_sse,
    stream_url,
)


def slow(seconds, value=None):
    def run(*args, **kwargs):
        time.sleep(seconds)
        return value

    return run


@pytest.fixture
def short_timeouts():
    with patch.dict(orchestrator.AGENT_TIMEOUTS, {k: 0.3 for k in orchestrator.AGENT_TIMEOUTS}):
        yield


@pytest.fixture
def snapshots(settings, tmp_path, mocked):  # noqa: F811
    """정상 결과로 u001 스냅샷을 만들어 둔다."""
    settings.DEMO_SNAPSHOT_DIR = tmp_path
    good = asyncio.run(orchestrator.run_plan("u001", use_cache=False))
    resilience.save_snapshot(good)
    return tmp_path


# ---------------------------------------------------------------------------
# 에이전트 단위: 하나가 실패·시간 초과여도 나머지는 그대로
# ---------------------------------------------------------------------------


def test_혜택_탐색이_시간을_넘기면_혜택만_비우고_나머지는_정상(mocked, short_timeouts):  # noqa: F811
    events = []
    with patch("agents.policy_rules.generate_json", side_effect=slow(1.0)):
        result = asyncio.run(orchestrator.run_plan("u001", on_event=events.append))

    assert result.degraded == ["benefits"]
    assert result.benefits.benefits == []
    assert result.spending.ai_explained is True  # 지출 분석은 Gemini 설명 그대로
    assert result.products.recommended_product_code == "A"
    assert result.plan.actions[0].ref_id == "A"
    assert result.guardrail.verdict == "pass"
    assert ("fallback", "benefits") in [(e["status"], e["agent"]) for e in events]
    assert [s.fallback for s in result.steps if s.agent == "benefits"] == [True]


def test_상품_비교가_실패하면_후보_없이_계획을_만든다(mocked):  # noqa: F811
    mocked["search_savings"].side_effect = ServiceUnavailable("BigQuery 503")

    result = asyncio.run(orchestrator.run_plan("u001"))

    assert result.degraded == ["products"]
    assert result.products.candidates == []
    assert result.products.monthly_deposit > 0
    assert all(a.action_type != "open_product" for a in result.plan.actions)
    assert result.benefits.benefits  # 혜택은 정상


def test_지출_분석_실패는_숫자만_쓴_템플릿_문장(mocked):  # noqa: F811
    mocked["spending_llm"].side_effect = RuntimeError("예상 못 한 오류")

    result = asyncio.run(orchestrator.run_plan("u001"))

    assert result.degraded == ["spending"]
    assert result.spending.ai_explained is False
    assert result.spending.summary.startswith("최근 3개월 평균")


def test_플래너와_가드레일이_느리면_템플릿_계획과_규칙_검사로_대체(mocked, short_timeouts):  # noqa: F811
    mocked["planner_llm"].side_effect = slow(1.0)
    mocked["guard_llm"].side_effect = slow(1.0)

    result = asyncio.run(orchestrator.run_plan("u001"))

    assert result.degraded == ["guardrail", "planner"]
    assert result.plan.ai_explained is False
    assert result.plan.actions  # 템플릿 행동
    assert result.guardrail.verdict == "pass"
    # 규칙 검사는 그대로 했고, Gemini 검사를 못 했다는 사실은 남긴다
    assert {i.rule_id for i in result.guardrail.issues} == {"LLM_CHECK_SKIPPED"}


def test_대체_결과가_섞이면_캐시하지_않는다(mocked):  # noqa: F811
    mocked["search_savings"].side_effect = ServiceUnavailable("503")
    asyncio.run(orchestrator.run_plan("u001"))
    mocked["search_savings"].side_effect = None

    result = asyncio.run(orchestrator.run_plan("u001"))

    assert result.source == "live"
    assert result.degraded == []


def test_캐시에서_온_결과는_source_cache(mocked):  # noqa: F811
    asyncio.run(orchestrator.run_plan("u001"))

    assert asyncio.run(orchestrator.run_plan("u001")).source == "cache"


def test_없는_사용자는_대체하지_않는다(mocked):  # noqa: F811
    mocked["get_user_profile"].side_effect = ToolNotFound("없음")

    with pytest.raises(ToolNotFound):
        asyncio.run(orchestrator.run_plan("u999"))


# ---------------------------------------------------------------------------
# 요청 단위: 데이터 실패·전체 시간 초과·block → 스냅샷
# ---------------------------------------------------------------------------


def test_데이터_조회가_실패하면_스냅샷(snapshots, mocked):  # noqa: F811
    mocked["get_monthly_spending"].side_effect = ServiceUnavailable("BigQuery 503")

    result = asyncio.run(resilience.serve_plan("u001"))

    assert result.source == "snapshot"
    assert result.plan.actions[0].ref_id == "A"


def test_전체_시간_한도를_넘기면_스냅샷(snapshots, mocked):  # noqa: F811
    mocked["planner_llm"].side_effect = slow(1.0, None)
    with patch.object(resilience, "PLAN_DEADLINE_SECONDS", 0.3):
        result = asyncio.run(resilience.serve_plan("u001"))

    assert result.source == "snapshot"


def test_가드레일이_block_하면_스냅샷(snapshots, mocked):  # noqa: F811
    blocked = orchestrator.UserPlan.model_validate(
        asyncio.run(orchestrator.run_plan("u001", use_cache=False)).model_dump()
        | {
            "guardrail": {
                "verdict": "block",
                "issues": [
                    {"rule_id": "TEXT_ADVICE_LLM", "severity": "error", "path": "x", "message": "x"}
                ],
                "disclaimers": [],
            }
        }
    )
    with patch.object(orchestrator, "run_plan", return_value=blocked):
        result = asyncio.run(resilience.serve_plan("u001"))

    assert result.source == "snapshot"
    assert result.guardrail.verdict == "pass"


def test_스냅샷이_없거나_목표를_바꾼_요청이면_원래_오류(snapshots, mocked):  # noqa: F811
    mocked["get_monthly_spending"].side_effect = ServiceUnavailable("503")

    # MCP 도구 오류는 ToolCallError 로 올라온다
    with pytest.raises(ToolCallError):
        asyncio.run(resilience.serve_plan("u002"))  # 스냅샷 없음
    with pytest.raises(ToolCallError):
        asyncio.run(resilience.serve_plan("u001", goal_amount=5_000_000))


def test_시간_초과에_스냅샷도_없으면_TimeoutError(settings, tmp_path, mocked):  # noqa: F811
    settings.DEMO_SNAPSHOT_DIR = tmp_path
    mocked["planner_llm"].side_effect = slow(1.0, None)
    with (
        patch.object(resilience, "PLAN_DEADLINE_SECONDS", 0.3),
        pytest.raises(TimeoutError),
    ):
        asyncio.run(resilience.serve_plan("u001"))


def test_스냅샷_경로는_사용자_ID_형식만_받는다(settings, tmp_path):
    settings.DEMO_SNAPSHOT_DIR = tmp_path

    assert resilience.snapshot_path("../etc/passwd") is None
    assert resilience.load_snapshot("u001") is None
    assert resilience.snapshot_path("u001") == tmp_path / "u001.json"


def test_정상이_아닌_결과는_스냅샷으로_저장하지_않는다(mocked):  # noqa: F811
    mocked["search_savings"].side_effect = ServiceUnavailable("503")
    degraded = asyncio.run(orchestrator.run_plan("u001"))
    mocked["search_savings"].side_effect = None
    good = asyncio.run(orchestrator.run_plan("u001", use_cache=False))

    assert resilience.snapshot_problems(good) == []
    assert "대체 결과 ['products']" in resilience.snapshot_problems(degraded)


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_스냅샷_API(client, snapshots):
    url = reverse("api-1.0.0:user-plan-snapshot", kwargs={"user_id": "u001"})
    missing = reverse("api-1.0.0:user-plan-snapshot", kwargs={"user_id": "u002"})

    response = client.get(url)

    assert response.status_code == 200
    assert response.json()["source"] == "snapshot"
    assert client.get(missing).status_code == 404


@pytest.mark.django_db
def test_POST_plan_데이터_실패는_스냅샷(client, snapshots, mocked):  # noqa: F811
    mocked["find_leaks"].side_effect = ServiceUnavailable("503")

    response = client.post(reverse("api-1.0.0:user-plan", kwargs={"user_id": "u001"}))

    assert response.status_code == 200
    assert response.json()["source"] == "snapshot"


@pytest.mark.django_db
def test_POST_plan_시간_초과에_스냅샷도_없으면_504(client, settings, tmp_path, mocked):  # noqa: F811
    settings.DEMO_SNAPSHOT_DIR = tmp_path
    mocked["planner_llm"].side_effect = slow(1.0, None)
    with patch.object(resilience, "PLAN_DEADLINE_SECONDS", 0.3):
        response = client.post(reverse("api-1.0.0:user-plan", kwargs={"user_id": "u001"}))

    assert response.status_code == 504


def test_SSE_데이터_실패면_단계_오류_뒤_스냅샷_결과(client, snapshots, mocked):  # noqa: F811
    mocked["get_user_profile"].side_effect = ServiceUnavailable("503")

    events = parse_sse(client.get(stream_url()).streaming_content)

    steps = [e for kind, e in events if kind == "step"]
    assert (steps[1]["status"], steps[1]["agent"]) == ("error", "data")
    assert events[-1][0] == "result"
    assert events[-1][1]["source"] == "snapshot"


def test_가드레일_Gemini_검사를_못_한_결과도_스냅샷으로_쓰지_않는다(mocked):  # noqa: F811
    from agents.llm import LLMError

    mocked["guard_llm"].side_effect = LLMError("429")

    plan = asyncio.run(orchestrator.run_plan("u001", use_cache=False))

    assert plan.guardrail.verdict == "pass"
    assert "가드레일 Gemini 검사 못 함" in resilience.snapshot_problems(plan)


# ---------------------------------------------------------------------------
# 데모 모드
# ---------------------------------------------------------------------------


def test_데모_모드는_저장_결과를_진행_이벤트와_함께_줄인_시간으로_재생한다(snapshots, mocked):  # noqa: F811
    for m in mocked.values():
        m.reset_mock()
    steps, tools, partials = [], [], []

    import time as _time

    began = _time.perf_counter()
    result = asyncio.run(
        resilience.replay_demo(
            "u001",
            on_event=steps.append,
            on_tool=tools.append,
            on_partial=partials.append,
            seconds=0.3,
        )
    )
    elapsed = _time.perf_counter() - began

    assert result.source == "demo"
    assert elapsed < 1.5
    assert (steps[0]["status"], steps[0]["agent"]) == ("start", "data")
    assert {e["agent"] for e in steps} >= {"data", "spending", "benefits", "products", "planner"}
    done_tools = sorted(e["tool"] for e in tools if e["status"] == "done")
    assert done_tools == sorted(result.tool_calls)
    assert sorted(p["section"] for p in partials) == ["benefits", "products", "spending"]
    assert partials[0]["data"] == getattr(result, partials[0]["section"]).model_dump(mode="json")
    for m in mocked.values():
        m.assert_not_called()  # Gemini·BigQuery 를 부르지 않는다


def test_데모_모드에_저장_결과가_없으면_404_이벤트(client, settings, tmp_path, mocked):  # noqa: F811
    settings.DEMO_SNAPSHOT_DIR = tmp_path

    events = parse_sse(client.get(stream_url(), {"demo": "true"}).streaming_content)

    assert events[-1] == ("error", {"status": 404, "message": "사용자를 찾을 수 없습니다."})


def test_SSE_demo_true_는_재생_결과(client, snapshots, mocked):  # noqa: F811
    from unittest.mock import patch as _patch

    with _patch.object(resilience, "DEMO_SECONDS", 0.2):
        events = parse_sse(client.get(stream_url(), {"demo": "true"}).streaming_content)

    assert events[-1][0] == "result"
    assert events[-1][1]["source"] == "demo"
    assert {kind for kind, _ in events[:-1]} == {"step", "tool", "partial"}
