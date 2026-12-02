"""Vertex AI Gemini 호출. 응답은 항상 Pydantic 계약으로 받는다(구조화 출력)."""

import logging
import threading
from functools import lru_cache

import google.auth
from django.conf import settings
from google import genai
from google.genai import types
from pydantic import BaseModel, ValidationError

logger = logging.getLogger(__name__)

# 요청 하나의 한도. 에이전트 단위 한도(orchestrator.AGENT_TIMEOUTS)가 따로 있어 길게 잡지 않는다
TIMEOUT_MS = 20_000


class LLMError(Exception):
    """Gemini 호출 실패 또는 계약에 맞지 않는 응답."""


_client_lock = threading.Lock()


def get_client() -> genai.Client:
    """프로세스에 하나뿐인 Gemini 클라이언트.

    여러 스레드가 처음 동시에 부르면 클라이언트가 여러 개 생기고, 버려진 쪽이 GC 될 때
    연결을 닫아 다른 스레드의 요청이 'client has been closed' 로 실패한다.
    그래서 잠금으로 하나만 만든다.
    """
    with _client_lock:
        return _create_client()


@lru_cache(maxsize=1)
def _create_client() -> genai.Client:
    project = settings.GCP_PROJECT_ID or google.auth.default()[1]
    return genai.Client(
        vertexai=True,
        project=project,
        location=settings.VERTEX_LOCATION,
        http_options=types.HttpOptions(
            timeout=TIMEOUT_MS,
            # 429(쿼터)·5xx 는 지수 백오프로 재시도
            retry_options=types.HttpRetryOptions(
                attempts=2, initial_delay=1.0, max_delay=4.0, http_status_codes=[429, 500, 503]
            ),
        ),
    )


def generate_json[T: BaseModel](
    prompt: str,
    schema: type[T],
    *,
    system: str,
    temperature: float = 0.3,
    light: bool = False,
    timeout_ms: int | None = None,
) -> T:
    """prompt 에 대한 Gemini 응답을 schema 로 검증해 돌려준다. 실패하면 LLMError.

    light=True 면 빠른 모델(VERTEX_MODEL_LIGHT)을 쓴다: 이미 계산된 숫자를 해석하거나
    문장을 분류하는 가벼운 일용.
    timeout_ms: 이 요청만의 한도 (기본 TIMEOUT_MS). 가끔 수십 초씩 늦는 응답을 빨리 끊고
    다시 요청하려는 곳(플래너)에서 짧게 준다.
    """
    model = settings.VERTEX_MODEL_LIGHT if light else settings.VERTEX_MODEL
    config = types.GenerateContentConfig(
        system_instruction=system,
        response_mime_type="application/json",
        response_json_schema=schema.model_json_schema(),
        temperature=temperature,
    )
    if timeout_ms is not None:
        config.http_options = types.HttpOptions(timeout=timeout_ms)
    if model.startswith("gemini-3"):
        # 설명 문장만 쓰는 작업이라 깊은 추론이 필요 없다. 지연을 줄인다
        config.thinking_config = types.ThinkingConfig(thinking_level=types.ThinkingLevel.LOW)
    try:
        response = get_client().models.generate_content(model=model, contents=prompt, config=config)
        return schema.model_validate_json(response.text or "")
    except ValidationError as exc:
        raise LLMError(f"응답이 {schema.__name__} 계약과 맞지 않습니다: {exc}") from exc
    except Exception as exc:  # 네트워크·인증·쿼터 오류
        logger.warning("Gemini 호출 실패: %s", exc)
        raise LLMError(f"Gemini 호출 실패: {exc}") from exc
