"""데이터 갱신 배치: 외부 OpenAPI(온통청년·금감원) → BigQuery (manage.py refresh_data).

요청 때는 BigQuery 만 읽는다. 이 배치가 Cloud Run Job 으로 주기적으로 돈다
(infra/refresh-job-setup.sh: 정책 주 1회, 적금 월 1회).

1. 한 번에: 정책 수집 → 임베딩 → 자격 조건 추출 / 적금 수집 → 우대 조건 추출 → 페르소나 확인
2. 적금은 금감원 공시가 월 단위라 공시월(dcls_month)이 그대로면 건너뛴다
3. 바뀐 것만: 원문 해시(source_hash)와 모델·프롬프트가 같으면 이전 임베딩·추출 결과를 그대로 쓴다.
   Gemini 호출이 매번 수백 건에서 바뀐 몇 건으로 줄고, 같은 정책의 판정도 흔들리지 않는다
4. 안전하게 교체: 임시 표(<표>__staging)에 다 만든 뒤 복사 작업 한 번으로 바꾼다 (원자적).
   행 수가 크게 줄면(수집 이상) 바꾸지 않고 멈춘다. 적금은 상품·금리 두 표라, 바꾸는 동안에도
   조회가 어긋나지 않게 직전 공시월을 함께 남긴다 (조회는 늘 최신 공시월만 읽는다)
5. 확인: 세 사람 계획을 다시 만들어 시연용 스냅샷과 혜택 판정·추천 상품이 달라졌는지 알린다
"""

import asyncio
import hashlib
import json
import logging
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

from django.conf import settings
from google.api_core.exceptions import GoogleAPIError
from google.cloud import bigquery

from agents import policy_rules
from agents.embeddings import embed
from agents.llm import LLMError
from agents.schemas import PolicyDoc
from core.bigquery import get_client, query, table_id

logger = logging.getLogger(__name__)

STAGING_SUFFIX = "__staging"
# 새로 받은 행이 이전보다 이만큼 넘게 줄면 수집 이상으로 보고 바꾸지 않는다
MAX_SHRINK = 0.3
PERSONAS = ("u001", "u002", "u003")


class RefreshError(Exception):
    """갱신을 멈춰야 하는 이상 (이전 데이터는 그대로 남는다)."""


@dataclass
class StepResult:
    """한 단계의 결과 요약 (명령 출력용)."""

    name: str
    total: int = 0
    reused: int = 0
    updated: int = 0
    failed: list[str] = field(default_factory=list)
    skipped: str | None = None
    note: str | None = None

    def line(self) -> str:
        if self.skipped:
            return f"{self.name}: 건너뜀 ({self.skipped})"
        detail = self.note or f"새로 처리 {self.updated}, 그대로 {self.reused}"
        text = f"{self.name}: {self.total}개 ({detail})"
        if self.failed:
            text += f", 실패 {len(self.failed)}: " + ", ".join(self.failed[:5])
        return text


# ---------------------------------------------------------------------------
# 공통: 해시 · 이전 결과 · 원자적 교체
# ---------------------------------------------------------------------------


def content_hash(value: Any) -> str:
    """원문이 바뀌었는지 보는 짧은 해시 (키 순서와 상관없이 같은 값이면 같다)."""
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def row_count(name: str) -> int:
    try:
        return get_client().get_table(table_id(name)).num_rows or 0
    except GoogleAPIError:
        return 0


def existing(name: str, key: str, columns: str) -> dict[str, dict[str, Any]]:
    """이전 결과 (key → 행). 표나 열이 아직 없으면(처음, 해시 열 추가 전) 빈 dict → 전부 새로."""
    try:
        rows = query(f"SELECT {key}, {columns} FROM `{table_id(name)}`")
    except GoogleAPIError as exc:
        logger.info("%s 이전 결과 없음 → 전부 새로 처리 (%s)", name, type(exc).__name__)
        return {}
    return {r[key]: _jsonable(r) for r in rows}


def replace_table(
    name: str, rows: list[dict[str, Any]], schema: list[bigquery.SchemaField], *, previous: int
) -> None:
    """임시 표에 적재한 뒤 복사 한 번으로 바꾼다. 행이 없거나 크게 줄면 RefreshError."""
    if not rows:
        raise RefreshError(f"{name}: 새 행이 없어 바꾸지 않음 (이전 {previous}행 유지)")
    if previous and len(rows) < previous * (1 - MAX_SHRINK):
        raise RefreshError(
            f"{name}: 행이 {previous} → {len(rows)} 으로 크게 줄어 바꾸지 않음 "
            f"(수집 이상일 수 있음, 확인 후 --force)"
        )
    force_replace(name, rows, schema)


def force_replace(name: str, rows: list[dict[str, Any]], schema: list[bigquery.SchemaField]):
    client = get_client()
    staging, target = table_id(name + STAGING_SUFFIX), table_id(name)
    client.load_table_from_json(
        [_jsonable(r) for r in rows],
        staging,
        job_config=bigquery.LoadJobConfig(
            schema=schema, write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE
        ),
    ).result()
    # 복사 작업은 원자적: 요청은 바꾸기 전 표나 바꾼 뒤 표 중 하나만 본다 (스키마도 함께 바뀐다)
    client.copy_table(
        staging,
        target,
        job_config=bigquery.CopyJobConfig(
            write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE
        ),
    ).result()
    client.delete_table(staging, not_found_ok=True)
    logger.info("%s 교체: %d행", target, len(rows))


def _jsonable(row: dict[str, Any]) -> dict[str, Any]:
    """BigQuery 조회 결과(날짜·시각 객체)를 다시 적재할 수 있는 JSON 값으로."""
    return {k: _value(v) for k, v in row.items()}


def _value(v: Any) -> Any:
    if isinstance(v, datetime | date):
        return v.isoformat()
    if isinstance(v, list):
        return [_value(x) for x in v]
    if isinstance(v, dict):
        return _jsonable(v)
    return v


def _now() -> str:
    return datetime.now(UTC).isoformat()


# ---------------------------------------------------------------------------
# 청년정책: 수집 → 임베딩 → 자격 조건
# ---------------------------------------------------------------------------


def policy_hash(row: dict[str, Any]) -> str:
    """정책 원문 해시 (임베딩·자격 조건 추출에 쓰는 문서와 같은 내용)."""
    from agents.management.commands.ingest_youth_policies import to_markdown

    return content_hash(to_markdown(row))


def refresh_policies(api_key: str, *, force: bool = False) -> tuple[list[dict], StepResult]:
    from agents.management.commands import ingest_youth_policies as ingest

    rows = [r for r in (ingest.to_row(p) for p in ingest.fetch_all(api_key)) if r is not None]
    previous = 0 if force else row_count(ingest.TABLE)
    replace_table(ingest.TABLE, rows, ingest.BQ_SCHEMA, previous=previous)
    active = sum(bool(r["is_active"]) for r in rows)
    return rows, StepResult("정책 수집", total=len(rows), note=f"진행 중 {active}")


def load_policy_rows() -> list[dict[str, Any]]:
    """BigQuery youth_policies 전체 (명령을 따로 돌릴 때: 임베딩·자격 조건만 다시)."""
    from agents.management.commands.ingest_youth_policies import STRING_COLUMNS, TABLE

    columns = ", ".join(
        [*STRING_COLUMNS, "scope", "min_age", "max_age", "biz_start", "biz_end", "is_active"]
    )
    return query(f"SELECT {columns} FROM `{table_id(TABLE)}` ORDER BY policy_id")


def refresh_embeddings(policies: list[dict[str, Any]], *, force: bool = False) -> StepResult:
    from agents.management.commands.embed_youth_policies import BQ_SCHEMA, EMBEDDING_TABLE
    from agents.management.commands.ingest_youth_policies import to_markdown

    old = (
        {}
        if force
        else existing(
            EMBEDDING_TABLE, "policy_id", "content, embedding, model, embedded_at, source_hash"
        )
    )
    rows, todo = [], []
    for p in policies:
        digest = policy_hash(p)
        prev = old.get(p["policy_id"])
        if prev and prev.get("source_hash") == digest and prev["model"] == settings.EMBEDDING_MODEL:
            rows.append(prev)
        else:
            todo.append((p, digest))
    vectors = embed([to_markdown(p) for p, _ in todo]) if todo else []
    now = _now()
    rows += [
        {
            "policy_id": p["policy_id"],
            "content": to_markdown(p),
            "embedding": vector,
            "model": settings.EMBEDDING_MODEL,
            "embedded_at": now,
            "source_hash": digest,
        }
        for (p, digest), vector in zip(todo, vectors, strict=True)
    ]
    replace_table(EMBEDDING_TABLE, rows, BQ_SCHEMA, previous=len(old))
    return StepResult(
        "정책 임베딩", total=len(rows), updated=len(todo), reused=len(rows) - len(todo)
    )


def requirements_hash(row: dict[str, Any]) -> str:
    """정책 원문 + 추출 지시문 (지시문을 고치면 전부 다시 추출한다)."""
    return content_hash([policy_hash(row), policy_rules.SYSTEM, settings.VERTEX_MODEL])


def extract_requirements(docs: list[PolicyDoc], workers: int = 4) -> tuple[dict, list[str]]:
    """정책을 묶음으로 나눠 동시에 구조화한다.

    (policy_id → PolicyRequirements, 실패한 정책 이름)
    """
    batches = [docs[i : i + policy_rules.BATCH] for i in range(0, len(docs), policy_rules.BATCH)]
    found: dict = {}
    failed: list[str] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(_retrying(policy_rules.extract), batch): batch for batch in batches}
        for future in as_completed(futures):
            try:
                found |= future.result()
            except LLMError:
                failed += [d.name for d in futures[future]]
    failed += [d.name for d in docs if d.policy_id not in found and d.name not in failed]
    return found, failed


def refresh_requirements(
    policies: list[dict[str, Any]], *, force: bool = False, workers: int = 4
) -> StepResult:
    from agents.management.commands.extract_policy_requirements import BQ_SCHEMA
    from agents.tools import REQUIREMENTS_TABLE

    active = [p for p in policies if p.get("is_active")]
    old = existing(
        REQUIREMENTS_TABLE, "policy_id", "name, requirements, model, extracted_at, source_hash"
    )
    rows, todo = [], []
    for p in active:
        digest = requirements_hash(p)
        prev = old.get(p["policy_id"])
        if not force and prev and prev.get("source_hash") == digest:
            rows.append(prev)
        else:
            todo.append((p, digest))
    found, failed = extract_requirements([_doc(p) for p, _ in todo], workers)
    now = _now()
    for p, digest in todo:
        if p["policy_id"] in found:
            rows.append(
                {
                    "policy_id": p["policy_id"],
                    "name": p["name"],
                    "requirements": found[p["policy_id"]].model_dump_json(),
                    "model": settings.VERTEX_MODEL,
                    "extracted_at": now,
                    "source_hash": digest,
                }
            )
        elif prev := old.get(p["policy_id"]):
            rows.append(prev)  # 이번에 실패하면 이전 결과를 남긴다 (해시가 달라 다음에 다시 시도)
    replace_table(REQUIREMENTS_TABLE, rows, BQ_SCHEMA, previous=0 if force else len(old))
    updated = len(todo) - len(failed)
    return StepResult(
        "정책 자격 조건",
        total=len(rows),
        updated=updated,
        reused=len(active) - len(todo),
        failed=failed,
    )


def _doc(row: dict[str, Any]) -> PolicyDoc:
    fields = {k: row.get(k) for k in PolicyDoc.model_fields if k in row}
    return PolicyDoc(**fields, distance=0.0)


# ---------------------------------------------------------------------------
# 적금: 수집(공시월이 바뀔 때만) → 우대 조건
# ---------------------------------------------------------------------------


def latest_month(name: str = "saving_products") -> str | None:
    try:
        rows = query(f"SELECT MAX(dcls_month) AS month FROM `{table_id(name)}`")
    except GoogleAPIError:
        return None
    return rows[0]["month"] if rows else None


def refresh_saving_products(
    api_key: str, groups: Iterable[str], *, force: bool = False
) -> StepResult:
    from agents.management.commands import ingest_saving_products as fss

    base, options = fss.fetch_all(api_key, groups)
    month = max(r["dcls_month"] for r in base)
    current = latest_month()
    if not force and month == current:
        return StepResult("적금 수집", total=len(base), skipped=f"공시월 {month} 그대로")
    now = _now()
    products = fss.clean(base, fss.PRODUCT_SCHEMA, now)
    rates = fss.clean(options, fss.OPTION_SCHEMA, now)
    # 직전 공시월을 함께 남긴다: 금리 표를 먼저, 상품 표를 나중에 바꾸면 그 사이에도
    # '상품의 최신 공시월 = 금리 표에 있는 공시월'이 늘 맞는다
    keep = _month_rows("saving_options", current) if current and current != month else []
    replace_table(
        "saving_options",
        rates + keep,
        fss.OPTION_SCHEMA,
        previous=0 if force else row_count("saving_options"),
    )
    keep = _month_rows("saving_products", current) if current and current != month else []
    replace_table(
        "saving_products",
        products + keep,
        fss.PRODUCT_SCHEMA,
        previous=0 if force else row_count("saving_products"),
    )
    return StepResult(
        f"적금 수집 (공시월 {current} → {month})", total=len(products), updated=len(products)
    )


def _month_rows(name: str, month: str) -> list[dict[str, Any]]:
    rows = query(f"SELECT * FROM `{table_id(name)}` WHERE dcls_month = @month", {"month": month})
    return [_jsonable(r) for r in rows]


def conditions_hash(product: dict[str, Any]) -> str:
    from agents.management.commands.extract_saving_conditions import SYSTEM

    source = {k: product.get(k) for k in SOURCE_FIELDS}
    return content_hash([source, SYSTEM, settings.VERTEX_MODEL])


# 우대 조건 추출에 쓰는 원문 (공시월·적재 시각처럼 매달 바뀌는 값은 뺀다)
SOURCE_FIELDS = (
    "bank_name",
    "product_name",
    "join_member",
    "spcl_cnd",
    "etc_note",
    "max_limit",
    "base_rate",
    "max_rate",
    "terms",
)


def refresh_saving_conditions(*, force: bool = False, workers: int = 4) -> StepResult:
    from agents.management.commands import extract_saving_conditions as cmd
    from agents.tools import CONDITIONS_TABLE

    products = cmd.load_products()
    old = existing(CONDITIONS_TABLE, "product_code", "* EXCEPT (product_code)")
    rows, todo = [], []
    for p in products:
        digest = conditions_hash(p)
        prev = old.get(p["product_code"])
        if not force and prev and prev.get("source_hash") == digest:
            # 원문이 같으면 이전 추출 그대로, 공시월·공시 금리 차만 새 값으로
            rows.append({**prev, "dcls_month": p["dcls_month"], "source_bonus_gap": p["bonus_gap"]})
        else:
            todo.append((p, digest))
    failed: list[str] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(_retrying(cmd.extract), p): (p, digest) for p, digest in todo}
        for future in as_completed(futures):
            p, digest = futures[future]
            try:
                rows.append({**future.result(), "source_hash": digest})
            except LLMError:
                failed.append(p["product_name"])
                if prev := old.get(p["product_code"]):
                    rows.append({**prev, "dcls_month": p["dcls_month"]})
    rows.sort(key=lambda r: (r["fin_co_no"], r["product_code"]))
    replace_table(CONDITIONS_TABLE, rows, cmd.BQ_SCHEMA, previous=0 if force else len(old))
    return StepResult(
        "적금 우대 조건",
        total=len(rows),
        updated=len(todo) - len(failed),
        reused=len(products) - len(todo),
        failed=failed,
    )


def _retrying(fn: Callable) -> Callable:
    """Gemini 실패(LLMError)는 한 번 더 시도한다."""

    def run(*args):
        try:
            return fn(*args)
        except LLMError:
            return fn(*args)

    return run


# ---------------------------------------------------------------------------
# 처음 한 번: 지금 결과에 해시만 채우기 (다시 추출하지 않음)
# ---------------------------------------------------------------------------


def baseline() -> list[StepResult]:
    """지금 BigQuery 의 임베딩·추출 결과가 지금 원문으로 만든 것이라 보고 해시만 채운다.

    해시 열이 없으면 첫 갱신이 전부 다시 추출해 판정이 흔들릴 수 있다. 이미 맞는 결과는 그대로 두고
    다음 갱신부터 바뀐 것만 처리하게 한다. 원문이 없는(끝난) 정책·상품의 결과는 그대로 둔다.
    """
    from agents.management.commands import extract_saving_conditions as conditions_cmd
    from agents.management.commands.embed_youth_policies import BQ_SCHEMA as EMBED_SCHEMA
    from agents.management.commands.embed_youth_policies import EMBEDDING_TABLE
    from agents.management.commands.extract_policy_requirements import BQ_SCHEMA as REQ_SCHEMA
    from agents.tools import CONDITIONS_TABLE, REQUIREMENTS_TABLE

    policies = {p["policy_id"]: p for p in load_policy_rows()}
    products = {p["product_code"]: p for p in conditions_cmd.load_products()}
    jobs = [
        (EMBEDDING_TABLE, "policy_id", EMBED_SCHEMA, lambda k: _hash_of(policies, k, policy_hash)),
        (
            REQUIREMENTS_TABLE,
            "policy_id",
            REQ_SCHEMA,
            lambda k: _hash_of(policies, k, requirements_hash),
        ),
        (
            CONDITIONS_TABLE,
            "product_code",
            conditions_cmd.BQ_SCHEMA,
            lambda k: _hash_of(products, k, conditions_hash),
        ),
    ]
    results = []
    for name, key, schema, digest in jobs:
        columns = ", ".join(f.name for f in schema if f.name not in (key, "source_hash"))
        rows = list(existing(name, key, columns).values())
        filled = 0
        for r in rows:
            r["source_hash"] = digest(r[key])
            filled += r["source_hash"] is not None
        force_replace(name, rows, schema)
        results.append(StepResult(f"기준선 {name}", total=len(rows), note=f"해시 채움 {filled}"))
    return results


def _hash_of(source: dict, key: str, fn: Callable) -> str | None:
    return fn(source[key]) if key in source else None


# ---------------------------------------------------------------------------
# 5. 확인: 세 사람 결과가 시연용 스냅샷과 달라졌는지
# ---------------------------------------------------------------------------


def persona_changes(personas: Iterable[str] = PERSONAS) -> list[str]:
    """새 데이터로 계획을 다시 만들어 스냅샷과 혜택 판정·추천 적금을 비교한다 (달라진 점 목록)."""
    from agents import orchestrator
    from agents.resilience import snapshot_path

    changes: list[str] = []
    for uid in personas:
        path = snapshot_path(uid)
        if path is None or not path.exists():
            changes.append(f"{uid}: 스냅샷 없음")
            continue
        before = json.loads(path.read_text(encoding="utf-8"))
        after = asyncio.run(orchestrator.run_plan(uid, use_cache=False))
        old = {b["name"]: b["eligibility"] for b in before["benefits"]["benefits"]}
        new = {b.name: b.eligibility.value for b in after.benefits.benefits}
        for name in sorted(old.keys() | new.keys()):
            if old.get(name) != new.get(name):
                changes.append(
                    f"{uid} 혜택 {name}: {old.get(name, '없음')} → {new.get(name, '없음')}"
                )
        old_pick = before["products"].get("recommended_product_code")
        if old_pick != after.products.recommended_product_code:
            changes.append(
                f"{uid} 추천 적금: {old_pick} → {after.products.recommended_product_code}"
            )
    return changes
