"""BigQuery 접근 모듈. 앱 전체에서 BigQuery 는 이 모듈을 통해서만 사용한다.

인증은 google 라이브러리 기본 순서를 따른다:
GOOGLE_APPLICATION_CREDENTIALS(서비스 계정 키) → gcloud ADC(사용자 로그인).

사용 예 (각 앱의 services.py 에서):
    from core.bigquery import query, table_id

    rows = query(
        f"SELECT fin_prdt_nm, kor_co_nm FROM `{table_id('saving_products')}` "
        "WHERE kor_co_nm = @bank LIMIT @limit",
        {"bank": "제주은행", "limit": 10},
    )
"""

import datetime as dt
from collections.abc import Mapping
from decimal import Decimal
from functools import lru_cache
from typing import Any

from django.conf import settings
from google.cloud import bigquery

# 파이썬 타입 → BigQuery 파라미터 타입 (bool 은 int 의 하위 타입이라 먼저 검사)
_PARAM_TYPES: list[tuple[type, str]] = [
    (bool, "BOOL"),
    (int, "INT64"),
    (float, "FLOAT64"),
    (Decimal, "NUMERIC"),
    (str, "STRING"),
    (dt.datetime, "TIMESTAMP"),  # datetime 은 date 의 하위 타입이라 먼저 검사
    (dt.date, "DATE"),
]


@lru_cache(maxsize=1)
def get_client() -> bigquery.Client:
    return bigquery.Client(project=settings.GCP_PROJECT_ID or None)


def table_id(name: str) -> str:
    """`project.dataset.table` 형식의 전체 테이블 ID."""
    project = settings.GCP_PROJECT_ID or get_client().project
    return f"{project}.{settings.BQ_DATASET}.{name}"


def _bq_type(value: Any) -> str:
    for py_type, bq_type in _PARAM_TYPES:
        if isinstance(value, py_type):
            return bq_type
    raise TypeError(f"BigQuery 파라미터로 쓸 수 없는 타입입니다: {type(value).__name__}")


def _to_param(
    name: str, value: Any
) -> bigquery.ScalarQueryParameter | bigquery.ArrayQueryParameter:
    if isinstance(value, list | tuple):
        if not value:
            raise ValueError(f"빈 리스트는 파라미터로 쓸 수 없습니다: {name}")
        return bigquery.ArrayQueryParameter(name, _bq_type(value[0]), list(value))
    scalar: Any = value
    return bigquery.ScalarQueryParameter(name, _bq_type(scalar), scalar)


def query(
    sql: str,
    params: Mapping[str, Any] | None = None,
    *,
    timeout: float = 30,
) -> list[dict[str, Any]]:
    """파라미터 바인딩(@name)으로 쿼리를 실행하고 행을 dict 리스트로 반환한다.

    값은 절대 SQL 문자열에 직접 넣지 말고 params 로 전달한다.
    스캔량이 BQ_MAX_BYTES_BILLED 를 넘으면 실행 전에 실패한다.
    """
    job_config = bigquery.QueryJobConfig(
        query_parameters=[_to_param(k, v) for k, v in (params or {}).items()],
        maximum_bytes_billed=settings.BQ_MAX_BYTES_BILLED,
    )
    job = get_client().query(sql, job_config=job_config, timeout=timeout)
    return [dict(row.items()) for row in job.result(timeout=timeout)]
