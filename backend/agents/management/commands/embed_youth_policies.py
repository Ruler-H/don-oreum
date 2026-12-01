"""청년정책 임베딩 배치: youth_policies → youth_policy_embeddings (BigQuery 벡터 검색용).

정책마다 RAG 문서(ingest_youth_policies 의 마크다운과 같은 내용)를 Vertex AI 임베딩으로
768차원 벡터로 바꿔 저장한다. 혜택 탐색 에이전트는 VECTOR_SEARCH 로 이 테이블을 찾는다.

    pdm run python manage.py ingest_youth_policies     # 1) 정책 수집
    pdm run python manage.py embed_youth_policies      # 2) 임베딩 (정책·모델이 바뀌면 다시)
"""

from datetime import UTC, datetime
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand
from google.cloud import bigquery

from agents.embeddings import DIMENSIONS, embed
from agents.management.commands.ingest_youth_policies import STRING_COLUMNS, to_markdown
from agents.management.commands.ingest_youth_policies import TABLE as POLICY_TABLE
from core.bigquery import get_client, query, table_id

EMBEDDING_TABLE = "youth_policy_embeddings"
BQ_SCHEMA = [
    bigquery.SchemaField("policy_id", "STRING", mode="REQUIRED"),
    bigquery.SchemaField("content", "STRING", description="임베딩한 정책 문서"),
    bigquery.SchemaField("embedding", "FLOAT64", mode="REPEATED"),
    bigquery.SchemaField("model", "STRING"),
    bigquery.SchemaField("embedded_at", "TIMESTAMP"),
]


class Command(BaseCommand):
    help = "youth_policies 의 정책 문서를 임베딩해 youth_policy_embeddings 에 적재한다."

    def handle(self, *args, **options):
        policies = load_policies()
        contents = [to_markdown(p) for p in policies]
        self.stdout.write(
            f"정책 {len(policies)}개 임베딩 ({settings.EMBEDDING_MODEL}, {DIMENSIONS}차원)"
        )
        vectors = embed(contents)
        now = datetime.now(UTC).isoformat()
        rows = [
            {
                "policy_id": p["policy_id"],
                "content": content,
                "embedding": vector,
                "model": settings.EMBEDDING_MODEL,
                "embedded_at": now,
            }
            for p, content, vector in zip(policies, contents, vectors, strict=True)
        ]
        job = get_client().load_table_from_json(
            rows,
            table_id(EMBEDDING_TABLE),
            job_config=bigquery.LoadJobConfig(
                schema=BQ_SCHEMA, write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE
            ),
        )
        job.result()
        self.stdout.write(f"{table_id(EMBEDDING_TABLE)} 에 {len(rows)}행 적재")


def load_policies() -> list[dict[str, Any]]:
    columns = ", ".join([*STRING_COLUMNS, "scope", "min_age", "max_age", "biz_start", "biz_end"])
    return query(f"SELECT {columns} FROM `{table_id(POLICY_TABLE)}` ORDER BY policy_id")
