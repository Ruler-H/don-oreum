"""시연 안정성: 실행 계획이 실패하거나 너무 느리면 미리 저장해 둔 정상 결과(스냅샷)로 대체한다.

    1. 에이전트 단위: orchestrator 가 에이전트마다 시간 한도를 두고,
       넘기거나 실패한 에이전트만 대체 결과로 바꾼다 (UserPlan.degraded).
    2. 요청 단위: serve_plan 이 전체 시간 한도(PLAN_DEADLINE_SECONDS)를 두고,
       넘기거나 데이터 조회부터 실패하거나 가드레일이 block 하면 스냅샷을 돌려준다
       (UserPlan.source="snapshot").

스냅샷은 기본 요청(최근 3개월, 저장된 목표)에만 쓴다.
목표를 바꾼 요청에 다른 목표의 결과를 보여 주지 않는다.
만들기: pdm run python manage.py snapshot_demo
(가드레일 통과·대체 없음·Gemini 설명이 모두 있는 결과만 저장).
"""

import asyncio
import logging
import re
from pathlib import Path

from django.conf import settings

from agents import (
    benefits,
    decisions,
    guardrail,
    handoffs,
    orchestrator,
    questions,
    reminders,
    whatif,
)
from agents.mcp_client import ToolNotFound
from agents.orchestrator import OnEvent, UserPlan
from agents.schemas import GuardrailInput, PlannerInput, Verdict
from agents.tools import DEFAULT_MONTHS

logger = logging.getLogger(__name__)

PLAN_DEADLINE_SECONDS = 50
_USER_ID = re.compile(r"^u\d{3}$")


def snapshot_path(user_id: str) -> Path | None:
    if not _USER_ID.match(user_id):
        return None  # 경로 조작 방지
    return Path(settings.DEMO_SNAPSHOT_DIR) / f"{user_id}.json"


def load_snapshot(user_id: str) -> UserPlan | None:
    path = snapshot_path(user_id)
    if path is None or not path.is_file():
        return None
    try:
        plan = UserPlan.model_validate_json(path.read_text(encoding="utf-8"))
    except ValueError:
        logger.exception("스냅샷을 읽지 못했습니다: %s", path)
        return None
    return backfill(plan).model_copy(update={"source": "snapshot"})


def backfill(plan: UserPlan) -> UserPlan:
    """예전 저장 결과에 없던 값('만약에' 계산 재료, 캘린더, 협업 기록)을 저장 결과로 채운다."""
    if plan.plan.what_if is None:
        base = whatif.base_of(plan.spending, plan.products, plan.plan.goal, plan.plan.loan_option)
        plan = plan.model_copy(update={"plan": plan.plan.model_copy(update={"what_if": base})})
    if any(
        b.detail_url is None and benefits.detail_url(b.benefit_id) for b in plan.benefits.benefits
    ):
        items = [
            b.model_copy(update={"detail_url": b.detail_url or benefits.detail_url(b.benefit_id)})
            for b in plan.benefits.benefits
        ]
        plan = plan.model_copy(
            update={"benefits": plan.benefits.model_copy(update={"benefits": items})}
        )
    # 캘린더 날짜는 오늘 기준이라 저장 결과는 늘 다시 만든다
    planner_input = PlannerInput(
        profile=plan.profile,
        goal=plan.plan.goal,
        spending=plan.spending,
        benefits=plan.benefits,
        products=plan.products,
        housing_loan=plan.plan.loan_option,
    )
    calendar = reminders.events_of(planner_input, plan.plan.actions)
    plan = plan.model_copy(update={"plan": plan.plan.model_copy(update={"calendar": calendar})})
    if not plan.guardrail.amounts and plan.guardrail.checks:
        inp = GuardrailInput(planner_input=planner_input, plan=plan.plan)
        amounts = guardrail.amount_matches(inp, guardrail.user_texts(inp))
        plan = plan.model_copy(
            update={"guardrail": plan.guardrail.model_copy(update={"amounts": amounts})}
        )
    if not plan.handoffs:
        items = handoffs.of(
            plan.profile,
            plan.spending,
            plan.benefits,
            plan.products,
            plan.plan,
            plan.guardrail,
            plan.degraded,
        )
        plan = plan.model_copy(update={"handoffs": items})
    if not plan.questions:
        asked = questions.of(
            plan.profile, plan.spending, plan.benefits, plan.products, plan.plan, plan.guardrail
        )
        plan = plan.model_copy(update={"questions": asked})
    if not plan.decisions:
        made = decisions.of(
            plan.profile,
            plan.spending,
            plan.benefits,
            plan.products,
            plan.plan,
            plan.guardrail,
            revisions=plan.revisions,
            degraded=plan.degraded,
        )
        plan = plan.model_copy(update={"decisions": made})
    return plan


def save_snapshot(plan: UserPlan) -> Path:
    path = snapshot_path(plan.profile.user_id)
    if path is None:
        raise ValueError(f"스냅샷을 저장할 수 없는 사용자 ID: {plan.profile.user_id}")
    path.parent.mkdir(parents=True, exist_ok=True)
    stored = plan.model_copy(update={"source": "live"})
    path.write_text(stored.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return path


def snapshot_problems(plan: UserPlan) -> list[str]:
    """스냅샷으로 저장하면 안 되는 이유 (없으면 빈 목록)."""
    problems = []
    if plan.guardrail.verdict != Verdict.PASS:
        problems.append(f"가드레일 {plan.guardrail.verdict.value}")
    if plan.degraded:
        problems.append(f"대체 결과 {plan.degraded}")
    if any(i.rule_id == "LLM_CHECK_SKIPPED" for i in plan.guardrail.issues):
        problems.append("가드레일 Gemini 검사 못 함")
    explained = {
        "spending": plan.spending.ai_explained,
        "benefits": plan.benefits.ai_explained,
        "products": plan.products.ai_explained or not plan.products.candidates,
        "plan": plan.plan.ai_explained,
    }
    problems += [f"{name} 템플릿 문장" for name, ok in explained.items() if not ok]
    return problems


async def serve_plan(
    user_id: str,
    *,
    months: int = DEFAULT_MONTHS,
    goal_amount: int | None = None,
    goal_months: int | None = None,
    on_event: OnEvent | None = None,
    on_tool: OnEvent | None = None,
    on_partial: OnEvent | None = None,
) -> UserPlan:
    """실행 계획을 만들고, 실패·시간 초과·block 이면 스냅샷으로 대체한다.

    스냅샷이 없으면 원래 예외(시간 초과는 TimeoutError)를 그대로 올린다.
    """
    default_request = months == DEFAULT_MONTHS and goal_amount is None and goal_months is None
    try:
        plan = await asyncio.wait_for(
            orchestrator.run_plan(
                user_id,
                months=months,
                goal_amount=goal_amount,
                goal_months=goal_months,
                on_event=on_event,
                on_tool=on_tool,
                on_partial=on_partial,
            ),
            PLAN_DEADLINE_SECONDS,
        )
    except ToolNotFound:
        raise
    except Exception as exc:
        snapshot = load_snapshot(user_id) if default_request else None
        if snapshot is None:
            raise
        logger.warning("실행 계획 실패·시간 초과(%r) → 시연용 스냅샷 (%s)", exc, user_id)
        return snapshot

    if plan.guardrail.verdict == Verdict.BLOCK and default_request:
        if snapshot := load_snapshot(user_id):
            logger.warning("가드레일 block → 시연용 스냅샷 (%s)", user_id)
            return snapshot
    return plan


# ---------------------------------------------------------------------------
# 데모 모드: 저장한 정상 결과를 진행 과정(단계·MCP 도구 이벤트)과 함께 다시 재생한다
# ---------------------------------------------------------------------------

DEMO_SECONDS = 8.0  # 원래 실행 시간을 이 길이로 줄여 재생


async def replay_demo(
    user_id: str,
    *,
    on_event: OnEvent | None = None,
    on_tool: OnEvent | None = None,
    on_partial: OnEvent | None = None,
    seconds: float | None = None,
) -> UserPlan:
    """시연용 스냅샷을 원래 단계 시각 그대로(비율만 줄여) 이벤트로 다시 보내고 결과를 돌려준다.

    Gemini·BigQuery 를 부르지 않아 네트워크·쿼터와 무관하게 같은 화면이 나온다.
    결과는 source="demo" 로 표시해 화면이 '미리 만든 결과'라고 알린다. 스냅샷이 없으면 LookupError.
    """
    snapshot = load_snapshot(user_id)
    if snapshot is None:
        raise LookupError(f"데모용 저장 결과가 없습니다: {user_id}")
    scale = (seconds or DEMO_SECONDS) / max(snapshot.total_seconds, 0.1)
    timeline: list[tuple[float, str, dict]] = []
    seen: set[str] = set()
    for s in snapshot.steps:
        begin, end = s.started_at * scale, (s.started_at + s.seconds) * scale
        status = "fallback" if s.fallback else "done"
        timeline.append((begin, "step", _step(s, "start", begin, None)))
        timeline.append((end, "step", _step(s, status, end, round(s.seconds, 2))))
        if s.agent in seen:  # 재작성 단계는 도구를 다시 부르지 않는다
            continue
        seen.add(s.agent)
        if s.agent in SECTIONS:  # 끝난 카드부터 먼저 보여 준다 (실제 실행과 같게)
            timeline.append((end, "partial", _partial(snapshot, s.agent)))
        tools = [t for t in snapshot.tool_calls if orchestrator.TOOL_AGENT.get(t) == s.agent]
        timeline += _tool_timeline(s.agent, tools, begin, end, parallel=s.agent == "data")

    loop = asyncio.get_running_loop()
    started = loop.time()
    for at, kind, event in sorted(timeline, key=lambda e: e[0]):
        await asyncio.sleep(max(0.0, at - (loop.time() - started)))
        callback = {"step": on_event, "tool": on_tool, "partial": on_partial}[kind]
        if callback is not None:
            callback(event)
    return snapshot.model_copy(update={"source": "demo"})


SECTIONS = ("spending", "benefits", "products")


def _partial(plan: UserPlan, section: str) -> dict:
    return orchestrator.PartialResult(
        section=section, data=getattr(plan, section).model_dump(mode="json")
    ).model_dump(mode="json")


def _tool_timeline(
    agent: str, tools: list[str], begin: float, end: float, *, parallel: bool
) -> list[tuple[float, str, dict]]:
    """단계 구간 안에 도구 호출을 배치한다. 데이터 조회는 모두 동시에, 나머지는 차례로 겹치게."""
    events = []
    for i, tool in enumerate(tools):
        if parallel:
            t0, t1 = begin, end
        else:
            t0 = begin + (end - begin) * i / (len(tools) + 1)
            t1 = begin + (end - begin) * (i + 1) / len(tools)
        events.append((t0, "tool", _tool(agent, tool, "start", t0, None)))
        events.append((t1, "tool", _tool(agent, tool, "done", t1, round(t1 - t0, 2))))
    return events


def _step(s, status: str, at: float, seconds: float | None) -> dict:
    return orchestrator.ProgressEvent(
        status=status, agent=s.agent, step=s.step, at=round(at, 2), seconds=seconds
    ).model_dump(mode="json")


def _tool(agent: str, tool: str, status: str, at: float, seconds: float | None) -> dict:
    return orchestrator.ToolEvent(
        status=status, agent=agent, tool=tool, at=round(at, 2), seconds=seconds
    ).model_dump(mode="json")
