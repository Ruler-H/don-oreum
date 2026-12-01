"""Vertex AI 텍스트 임베딩 (혜택 탐색 RAG). 정책 문서와 검색 쿼리를 같은 공간의 벡터로 바꾼다."""

from concurrent.futures import ThreadPoolExecutor

from django.conf import settings
from google.genai import types

from agents.llm import LLMError, get_client

DIMENSIONS = 768
BATCH_SIZE = 20  # 한 요청에 넣는 텍스트 수
MAX_CHARS = 6_000  # 문서가 길면 앞부분만 (정책 핵심은 앞에 있다)


def embed(texts: list[str], *, query: bool = False) -> list[list[float]]:
    """문서(query=False) 또는 검색 쿼리(query=True)를 768차원 벡터로 바꾼다. 실패하면 LLMError."""
    config = types.EmbedContentConfig(
        task_type="RETRIEVAL_QUERY" if query else "RETRIEVAL_DOCUMENT",
        output_dimensionality=DIMENSIONS,
    )
    batches = [texts[i : i + BATCH_SIZE] for i in range(0, len(texts), BATCH_SIZE)]
    client = get_client()  # 스레드에 나눠 주기 전에 하나를 잡아 둔다

    def run(batch: list[str]) -> list[list[float]]:
        response = client.models.embed_content(
            model=settings.EMBEDDING_MODEL,
            contents=[t[:MAX_CHARS] for t in batch],
            config=config,
        )
        vectors = [list(e.values or []) for e in response.embeddings or []]
        if len(vectors) != len(batch):
            raise LLMError(f"임베딩 개수가 다릅니다: 요청 {len(batch)}, 응답 {len(vectors)}")
        return vectors

    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            return [v for vectors in pool.map(run, batches) for v in vectors]
    except LLMError:
        raise
    except Exception as exc:
        raise LLMError(f"임베딩 실패: {exc}") from exc
