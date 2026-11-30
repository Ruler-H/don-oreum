"""BigQuery 클라이언트. 앱 전체에서 이 모듈로만 클라이언트를 만든다.

인증은 google 라이브러리 기본 순서를 따른다:
GOOGLE_APPLICATION_CREDENTIALS(서비스 계정 키) → gcloud ADC(사용자 로그인).
"""

from functools import lru_cache

from django.conf import settings
from google.cloud import bigquery


@lru_cache(maxsize=1)
def get_client() -> bigquery.Client:
    return bigquery.Client(project=settings.GCP_PROJECT_ID or None)


def table_id(name: str) -> str:
    """`project.dataset.table` 형식의 전체 테이블 ID."""
    project = settings.GCP_PROJECT_ID or get_client().project
    return f"{project}.{settings.BQ_DATASET}.{name}"
