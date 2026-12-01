"""온통청년 청년정책 수집 배치 (혜택 탐색 에이전트용).

제주(제주시·서귀포시)가 대상 지역에 들어간 정책을 받아 두 가지만 남긴다.
- 제주 정책: 대상 지역이 제주시·서귀포시뿐인 정책 (분야 무관)
- 전국 정책: 대상 지역이 전국(시군구 200곳 이상)인 금융·주거 정책 (청년도약계좌, 전월세 지원 등)

    # BigQuery youth_policies 적재
    pdm run python manage.py ingest_youth_policies
    # + 정책별 마크다운 문서 (RAG 코퍼스용)
    pdm run python manage.py ingest_youth_policies --export-dir ../data/policies
    # 적재 없이 요약만
    pdm run python manage.py ingest_youth_policies --dry-run

필요한 설정: YOUTH_API_KEY (.env). 키는 로그·오류 메시지에 남기지 않는다.
"""

import re
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import requests
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from google.cloud import bigquery

from core.bigquery import get_client, table_id

API_URL = "https://www.youthcenter.go.kr/go/ythip/getPlcy"
TABLE = "youth_policies"
JEJU_ZIP_CODES = frozenset({"50110", "50130"})  # 제주시, 서귀포시
NATIONAL_MIN_REGIONS = 200  # 시군구 코드가 이만큼 넘으면 전국 대상으로 본다
PAGE_SIZE = 100

# API 필드 → 테이블 컬럼
FIELDS = {
    "plcyNo": "policy_id",
    "plcyNm": "name",
    "plcyKywdNm": "keywords",
    "plcyExplnCn": "description",
    "plcySprtCn": "support",
    "lclsfNm": "category",
    "mclsfNm": "subcategory",
    "sprvsnInstCdNm": "supervising_org",
    "operInstCdNm": "operating_org",
    "aplyYmd": "apply_period",
    "plcyAplyMthdCn": "apply_method",
    "srngMthdCn": "screening",
    "sbmsnDcmntCn": "documents",
    "aplyUrlAddr": "apply_url",
    "refUrlAddr1": "ref_url",
    "addAplyQlfcCndCn": "extra_qualification",
    "ptcpPrpTrgtCn": "excluded_target",
    "earnEtcCn": "income_condition",
    "etcMttrCn": "etc",
}
STRING_COLUMNS = list(FIELDS.values())

BQ_SCHEMA = [
    *(bigquery.SchemaField(c, "STRING") for c in STRING_COLUMNS),
    bigquery.SchemaField("scope", "STRING", description="jeju | national"),
    bigquery.SchemaField("min_age", "INT64"),
    bigquery.SchemaField("max_age", "INT64"),
    bigquery.SchemaField("biz_start", "DATE"),
    bigquery.SchemaField("biz_end", "DATE"),
    bigquery.SchemaField("is_active", "BOOL", description="사업 종료일이 지나지 않음"),
    bigquery.SchemaField("region_count", "INT64"),
    bigquery.SchemaField("updated_at", "STRING", description="온통청년 최종 수정 시각"),
    bigquery.SchemaField("ingested_at", "TIMESTAMP"),
]


class Command(BaseCommand):
    help = "온통청년에서 제주·전국(금융·주거) 청년정책을 받아 BigQuery youth_policies 에 적재한다."

    def add_arguments(self, parser):
        parser.add_argument("--export-dir", type=Path, help="정책별 마크다운 문서를 쓸 폴더 (RAG)")
        parser.add_argument("--dry-run", action="store_true", help="적재하지 않고 요약만")

    def handle(self, *args, export_dir, dry_run, **options):
        if not settings.YOUTH_API_KEY:
            raise CommandError("YOUTH_API_KEY 가 설정되지 않았습니다 (.env 확인).")

        raw = fetch_all(settings.YOUTH_API_KEY)
        rows = [r for r in (to_row(p) for p in raw) if r is not None]
        jeju = sum(r["scope"] == "jeju" for r in rows)
        self.stdout.write(
            f"받은 정책 {len(raw)}개 → 선택 {len(rows)}개 "
            f"(제주 {jeju}, 전국 금융·주거 {len(rows) - jeju})"
        )

        if export_dir:
            export_dir.mkdir(parents=True, exist_ok=True)
            for r in rows:
                (export_dir / f"{r['policy_id']}.md").write_text(to_markdown(r), encoding="utf-8")
            self.stdout.write(f"문서 {len(rows)}개 → {export_dir}")

        if dry_run:
            for r in rows:
                self.stdout.write(
                    f"  [{r['scope']}] {r['category']} > {r['subcategory']} | {r['name']}"
                )
            return
        load(rows)
        self.stdout.write(f"{table_id(TABLE)} 에 {len(rows)}행 적재")


def fetch_all(api_key: str) -> list[dict[str, Any]]:
    """제주시·서귀포시가 대상에 들어간 정책을 모두 받는다 (페이지 단위)."""
    policies: list[dict[str, Any]] = []
    page = 1
    while True:
        params = {
            "apiKeyNm": api_key,
            "pageNum": page,
            "pageSize": PAGE_SIZE,
            "rtnType": "json",
            "zipCd": ",".join(sorted(JEJU_ZIP_CODES)),
        }
        try:
            response = requests.get(API_URL, params=params, timeout=30)
        except requests.RequestException as exc:  # 예외 메시지에 키가 든 URL 이 들어갈 수 있다
            raise CommandError(f"온통청년 API 요청 실패: {type(exc).__name__}") from None
        if response.status_code != 200:
            raise CommandError(f"온통청년 API 오류: HTTP {response.status_code}")
        result = response.json().get("result") or {}
        items = result.get("youthPolicyList") or []
        policies.extend(items)
        total = (result.get("pagging") or {}).get("totCount", 0)
        if not items or len(policies) >= total:
            return policies
        page += 1


def scope_of(policy: dict[str, Any]) -> str | None:
    zips = {z.strip() for z in (policy.get("zipCd") or "").split(",") if z.strip()}
    if zips and zips <= JEJU_ZIP_CODES:
        return "jeju"
    if len(zips) >= NATIONAL_MIN_REGIONS:
        return "national"
    return None


def is_finance_or_housing(policy: dict[str, Any]) -> bool:
    """대분류 '주거' 또는 중분류 '취약계층 및 금융지원'(자산형성·대출·채무조정 등).

    대분류 이름이 '금융･복지･문화'라 대분류로 거르면 건강·예술 정책까지 들어온다.
    """
    return "주거" in (policy.get("lclsfNm") or "") or "금융" in (policy.get("mclsfNm") or "")


def to_row(policy: dict[str, Any]) -> dict[str, Any] | None:
    """선택 대상이면 테이블 행, 아니면 None."""
    scope = scope_of(policy)
    if scope is None or (scope == "national" and not is_finance_or_housing(policy)):
        return None
    row: dict[str, Any] = {col: _clean(policy.get(key)) for key, col in FIELDS.items()}
    end = _date(policy.get("bizPrdEndYmd"))
    row.update(
        scope=scope,
        min_age=_int(policy.get("sprtTrgtMinAge"))
        if policy.get("sprtTrgtAgeLmtYn") == "Y"
        else None,
        max_age=_int(policy.get("sprtTrgtMaxAge"))
        if policy.get("sprtTrgtAgeLmtYn") == "Y"
        else None,
        biz_start=_iso(_date(policy.get("bizPrdBgngYmd"))),
        biz_end=_iso(end),
        is_active=end is None or end >= date.today(),
        region_count=len([z for z in (policy.get("zipCd") or "").split(",") if z.strip()]),
        updated_at=_clean(policy.get("lastMdfcnDt")),
        ingested_at=datetime.now(UTC).isoformat(),
    )
    return row


def to_markdown(row: dict[str, Any]) -> str:
    """RAG 코퍼스용 정책 문서 한 개."""
    age = (
        f"만 {row['min_age']}~{row['max_age']}세"
        if row["min_age"] is not None or row["max_age"] is not None
        else "제한 없음"
    )
    sections = [
        ("정책 번호", row["policy_id"]),
        ("대상 지역", "제주특별자치도 (제주시·서귀포시)" if row["scope"] == "jeju" else "전국"),
        ("분야", f"{row['category']} > {row['subcategory']}"),
        ("키워드", row["keywords"]),
        ("주관 기관", row["supervising_org"]),
        ("운영 기관", row["operating_org"]),
        ("지원 나이", age),
        ("소득 조건", row["income_condition"]),
        ("사업 기간", f"{row['biz_start'] or '?'} ~ {row['biz_end'] or '?'}"),
        ("신청 기간", row["apply_period"]),
        ("정책 설명", row["description"]),
        ("지원 내용", row["support"]),
        ("추가 자격 조건", row["extra_qualification"]),
        ("참여 제한 대상", row["excluded_target"]),
        ("신청 방법", row["apply_method"]),
        ("심사 방법", row["screening"]),
        ("제출 서류", row["documents"]),
        ("기타", row["etc"]),
        ("신청 사이트", row["apply_url"]),
        ("참고 사이트", row["ref_url"]),
    ]
    body = "\n\n".join(f"## {title}\n{value}" for title, value in sections if value)
    return f"# {row['name']}\n\n{body}\n"


def load(rows: list[dict[str, Any]]) -> None:
    job = get_client().load_table_from_json(
        rows,
        table_id(TABLE),
        job_config=bigquery.LoadJobConfig(
            schema=BQ_SCHEMA, write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE
        ),
    )
    job.result()


def _clean(value: Any) -> str | None:
    if value is None:
        return None
    text = re.sub(r"\r\n?", "\n", str(value)).strip()
    return text or None


def _int(value: Any) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number or None


def _date(value: Any) -> date | None:
    text = (value or "").strip()
    try:
        return datetime.strptime(text, "%Y%m%d").date() if text else None
    except ValueError:
        return None


def _iso(value: date | None) -> str | None:
    return value.isoformat() if value else None
