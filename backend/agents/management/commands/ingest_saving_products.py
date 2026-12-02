"""금감원 금융상품한눈에 적금 수집 (예전 data/fss_ingest.py 를 백엔드 명령으로 옮김).

은행권(기본)·저축은행 적금을 받아 BigQuery saving_products·saving_options 에 적재한다.
공시는 월 단위라, 공시월(dcls_month)이 그대로면 건너뛴다 (--force 로 다시).

    pdm run python manage.py ingest_saving_products
    pdm run python manage.py ingest_saving_products --groups 020000 030300   # 은행 + 저축은행
    pdm run python manage.py ingest_saving_products --dry-run                # 적재 없이 요약

필요한 설정: FSS_API_KEY (.env). 키는 로그·오류 메시지에 남기지 않는다.
정기 갱신은 refresh_data 가 이 수집과 우대 조건 추출을 함께 돌린다 (agents.refresh).
"""

from collections.abc import Iterable
from typing import Any

import requests
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from google.cloud import bigquery

API_URL = "https://finlife.fss.or.kr/finlifeapi/savingProductsSearch.json"
GROUP_NAMES = {"020000": "은행", "030300": "저축은행"}
DEFAULT_GROUPS = ("020000",)

PRODUCT_SCHEMA = [
    bigquery.SchemaField("dcls_month", "STRING"),
    bigquery.SchemaField("fin_co_no", "STRING"),
    bigquery.SchemaField("fin_prdt_cd", "STRING"),
    bigquery.SchemaField("kor_co_nm", "STRING"),
    bigquery.SchemaField("fin_prdt_nm", "STRING"),
    bigquery.SchemaField("fin_grp_no", "STRING"),
    bigquery.SchemaField("fin_grp_nm", "STRING"),
    bigquery.SchemaField("join_way", "STRING"),
    bigquery.SchemaField("mtrt_int", "STRING"),
    bigquery.SchemaField("spcl_cnd", "STRING"),
    bigquery.SchemaField("join_deny", "STRING"),
    bigquery.SchemaField("join_member", "STRING"),
    bigquery.SchemaField("etc_note", "STRING"),
    bigquery.SchemaField("max_limit", "INT64"),
    bigquery.SchemaField("dcls_strt_day", "STRING"),
    bigquery.SchemaField("dcls_end_day", "STRING"),
    bigquery.SchemaField("fin_co_subm_day", "STRING"),
    bigquery.SchemaField("ingested_at", "TIMESTAMP"),
]

OPTION_SCHEMA = [
    bigquery.SchemaField("dcls_month", "STRING"),
    bigquery.SchemaField("fin_co_no", "STRING"),
    bigquery.SchemaField("fin_prdt_cd", "STRING"),
    bigquery.SchemaField("intr_rate_type", "STRING"),
    bigquery.SchemaField("intr_rate_type_nm", "STRING"),  # 단리/복리
    bigquery.SchemaField("rsrv_type", "STRING"),
    bigquery.SchemaField("rsrv_type_nm", "STRING"),  # 정액적립식/자유적립식
    bigquery.SchemaField("save_trm", "INT64"),  # 저축 기간(개월)
    bigquery.SchemaField("intr_rate", "FLOAT64"),  # 기본 금리
    bigquery.SchemaField("intr_rate2", "FLOAT64"),  # 최고 우대 금리
    bigquery.SchemaField("ingested_at", "TIMESTAMP"),
]


class Command(BaseCommand):
    help = "금감원 적금 상품을 받아 BigQuery saving_products·saving_options 에 적재한다."

    def add_arguments(self, parser):
        parser.add_argument("--groups", nargs="+", default=list(DEFAULT_GROUPS))
        parser.add_argument("--force", action="store_true", help="공시월이 같아도 다시 적재")
        parser.add_argument("--dry-run", action="store_true", help="적재하지 않고 요약만")

    def handle(self, *args, groups, force, dry_run, **options):
        from agents import refresh

        if not settings.FSS_API_KEY:
            raise CommandError("FSS_API_KEY 가 설정되지 않았습니다 (.env 확인).")
        if dry_run:
            base, rates = fetch_all(settings.FSS_API_KEY, groups)
            months = sorted({r["dcls_month"] for r in base})
            self.stdout.write(f"상품 {len(base)}개, 금리 옵션 {len(rates)}개, 공시월 {months}")
            return
        result = refresh.refresh_saving_products(settings.FSS_API_KEY, groups, force=force)
        self.stdout.write(result.line())


def fetch_all(api_key: str, groups: Iterable[str]) -> tuple[list[dict], list[dict]]:
    base_rows: list[dict] = []
    option_rows: list[dict] = []
    for group in groups:
        base, options = fetch_group(api_key, group)
        base_rows += base
        option_rows += options
    if not base_rows:
        raise CommandError("금감원 API 에서 받은 상품이 없습니다.")
    return base_rows, option_rows


def fetch_group(api_key: str, group: str) -> tuple[list[dict], list[dict]]:
    """한 권역(은행/저축은행)의 적금 상품을 모든 페이지에 걸쳐 가져온다."""
    base_all, option_all = [], []
    page = 1
    while True:
        try:
            resp = requests.get(
                API_URL,
                params={"auth": api_key, "topFinGrpNo": group, "pageNo": page},
                timeout=30,
            )
        except requests.RequestException as exc:  # 예외 메시지에 키가 든 URL 이 들어갈 수 있다
            raise CommandError(f"금감원 API 요청 실패: {type(exc).__name__}") from None
        if resp.status_code != 200:
            raise CommandError(f"금감원 API 오류: HTTP {resp.status_code}")
        result = resp.json().get("result") or {}
        if result.get("err_cd") != "000":
            raise CommandError(f"금감원 API 오류 {result.get('err_cd')}: {result.get('err_msg')}")
        for row in result.get("baseList", []):
            base_all.append(
                {**row, "fin_grp_no": group, "fin_grp_nm": GROUP_NAMES.get(group, group)}
            )
        option_all.extend(result.get("optionList", []))
        if page >= int(result.get("max_page_no") or 1):
            return base_all, option_all
        page += 1


def clean(rows: list[dict], schema: list[bigquery.SchemaField], now: str) -> list[dict[str, Any]]:
    """스키마에 있는 필드만 남기고 타입을 맞춘다."""
    cleaned = []
    for row in rows:
        out: dict[str, Any] = {}
        for f in schema:
            value = row.get(f.name)
            if f.name == "ingested_at":
                out[f.name] = now
            elif f.field_type == "INT64":
                out[f.name] = _number(value, int)
            elif f.field_type == "FLOAT64":
                out[f.name] = _number(value, float)
            else:
                out[f.name] = None if value is None else str(value)
        cleaned.append(out)
    return cleaned


def _number(value: Any, kind: type) -> Any:
    if value in (None, ""):
        return None
    try:
        return kind(value)
    except (TypeError, ValueError):
        return None
