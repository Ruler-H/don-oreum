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

from agents import orchestrator
from agents.mcp_client import ToolNotFound
from agents.orchestrator import OnEvent, UserPlan
from agents.schemas import Verdict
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
    return plan.model_copy(update={"source": "snapshot"})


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
