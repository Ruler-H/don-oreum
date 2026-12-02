"""청년정책 임베딩 배치: youth_policies → youth_policy_embeddings (BigQuery 벡터 검색용).

정책마다 RAG 문서(ingest_youth_policies 의 마크다운과 같은 내용)를 Vertex AI 임베딩으로
768차원 벡터로 바꿔 저장한다. 혜택 탐색 에이전트는 VECTOR_SEARCH 로 이 테이블을 찾는다.

    pdm run python manage.py ingest_youth_policies     # 1) 정책 수집
    pdm run python manage.py embed_youth_policies      # 2) 임베딩 (전부 다시)
    pdm run python manage.py embed_youth_policies --changed-only   # 원문이 바뀐 정책만

정기 갱신은 refresh_data 가 바뀐 정책만 임베딩한다 (agents.refresh).
"""

from django.conf import settings
from django.core.management.base import BaseCommand
from google.cloud import bigquery

from agents import refresh
from agents.embeddings import DIMENSIONS
from core.bigquery import table_id

EMBEDDING_TABLE = "youth_policy_embeddings"
BQ_SCHEMA = [
    bigquery.SchemaField("policy_id", "STRING", mode="REQUIRED"),
    bigquery.SchemaField("content", "STRING", description="임베딩한 정책 문서"),
    bigquery.SchemaField("embedding", "FLOAT64", mode="REPEATED"),
    bigquery.SchemaField("model", "STRING"),
    bigquery.SchemaField("embedded_at", "TIMESTAMP"),
    bigquery.SchemaField("source_hash", "STRING", description="정책 원문 해시 (바뀐 것만 다시)"),
]


class Command(BaseCommand):
    help = "youth_policies 의 정책 문서를 임베딩해 youth_policy_embeddings 에 적재한다."

    def add_arguments(self, parser):
        parser.add_argument(
            "--changed-only", action="store_true", help="원문이 바뀐 정책만 (기본은 전부 다시)"
        )

    def handle(self, *args, changed_only, **options):
        self.stdout.write(f"임베딩 ({settings.EMBEDDING_MODEL}, {DIMENSIONS}차원)")
        result = refresh.refresh_embeddings(refresh.load_policy_rows(), force=not changed_only)
        self.stdout.write(f"{table_id(EMBEDDING_TABLE)}: {result.line()}")
