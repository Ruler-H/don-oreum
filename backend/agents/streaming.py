"""실행 계획 진행 상황을 SSE(Server-Sent Events)로 보낸다.

이벤트
    step    ProgressEvent — 에이전트 단계가 시작(start)·끝(done/fallback/error)
    tool    ToolEvent — 에이전트가 MCP 도구를 부름(start)·끝(done/error)
    result  UserPlan — 최종 결과 (마지막 이벤트)
    error   {"status": 404|502|504|500, "message": "..."} (마지막 이벤트)

실패·시간 초과면 resilience.serve_plan 이 스냅샷 결과(source="snapshot")를 result 로 보낸다.

15초마다 주석 줄(`: keep-alive`)을 보내 프록시가 연결을 끊지 않게 한다.

Django 는 서버 방식에 맞는 반복자만 흘려보낸다 (반대 방식이면 전부 모은 뒤 한 번에 보낸다).
그래서 ASGI(uvicorn, 배포)는 async 제너레이터,
WSGI(runserver, 개발)는 스레드 + 동기 제너레이터를 쓴다.
"""

import asyncio
import json
import logging
import queue
import threading
from collections.abc import AsyncIterator, Callable, Iterator
from typing import Any

from google.api_core.exceptions import GoogleAPIError

from agents import resilience
from agents.mcp_client import ToolCallError, ToolNotFound

logger = logging.getLogger(__name__)

HEARTBEAT_SECONDS = 15
HEARTBEAT = ": keep-alive\n\n"
_DONE = None


def sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def _produce(emit: Callable[[str | None], None], user_id: str, **options: Any) -> None:
    """계획을 만들며 이벤트를 emit 한다. 끝나면 _DONE."""
    try:
        plan = await resilience.serve_plan(
            user_id,
            on_event=lambda e: emit(sse("step", e)),
            on_tool=lambda e: emit(sse("tool", e)),
            **options,
        )
        emit(sse("result", plan.model_dump(mode="json")))
    except ToolNotFound:
        emit(sse("error", {"status": 404, "message": "사용자를 찾을 수 없습니다."}))
    except (ToolCallError, GoogleAPIError):
        logger.exception("실행 계획 스트림 실패")
        emit(sse("error", {"status": 502, "message": "실행 계획을 만들지 못했습니다."}))
    except TimeoutError:
        emit(sse("error", {"status": 504, "message": "시간이 너무 오래 걸렸습니다."}))
    except Exception:
        # 스트림은 이미 200 으로 시작했으므로 오류도 이벤트로 알려야 화면이 멈추지 않는다
        logger.exception("실행 계획 스트림 실패")
        emit(sse("error", {"status": 500, "message": "실행 계획을 만들지 못했습니다."}))
    finally:
        emit(_DONE)


async def stream_async(user_id: str, **options: Any) -> AsyncIterator[str]:
    """ASGI 용: 같은 이벤트 루프에서 계획을 만들며 이벤트가 생기는 대로 보낸다."""
    events: asyncio.Queue[str | None] = asyncio.Queue()
    task = asyncio.create_task(_produce(events.put_nowait, user_id, **options))
    try:
        while True:
            try:
                item = await asyncio.wait_for(events.get(), HEARTBEAT_SECONDS)
            except TimeoutError:
                yield HEARTBEAT
                continue
            if item is _DONE:
                return
            yield item
    finally:
        if not task.done():
            task.cancel()  # 브라우저가 연결을 끊으면 작업도 멈춘다


def stream_sync(user_id: str, **options: Any) -> Iterator[str]:
    """WSGI(개발 서버) 용: 별도 스레드의 이벤트 루프에서 계획을 만든다."""
    events: queue.Queue[str | None] = queue.Queue()
    threading.Thread(
        target=lambda: asyncio.run(_produce(events.put, user_id, **options)),
        name=f"plan-stream-{user_id}",
        daemon=True,
    ).start()
    while True:
        try:
            item = events.get(timeout=HEARTBEAT_SECONDS)
        except queue.Empty:
            yield HEARTBEAT
            continue
        if item is _DONE:
            return
        yield item
