"""청년정책 자격 조건 구조화 배치.

진행 중인 정책마다 원문을 Gemini 로 한 번 읽어 자격 조건(혼인·주거·고용·지역·소득과
프로필로 알 수 없는 나머지 조건)을 뽑아 policy_requirements 에 적재한다.
요청 때는 이 결과를 프로필과 코드로 비교해 판정한다 (agents.policy_rules).

    pdm run python manage.py extract_policy_requirements             # 전체 추출 후 적재 (덮어쓰기)
    pdm run python manage.py extract_policy_requirements --limit 6 --dry-run   # 6개만 출력

정책을 다시 수집(ingest_youth_policies)하면 이 명령도 다시 돌린다.
"""

import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from google.cloud import bigquery

from agents import policy_rules
from agents.llm import LLMError
from agents.schemas import PolicyDoc
from agents.tools import POLICY_BASE_COLUMNS, POLICY_TABLE, REQUIREMENTS_TABLE
from core.bigquery import get_client, query, table_id

BQ_SCHEMA = [
    bigquery.SchemaField("policy_id", "STRING", mode="REQUIRED"),
    bigquery.SchemaField("name", "STRING"),
    bigquery.SchemaField("requirements", "STRING", description="PolicyRequirements JSON"),
    bigquery.SchemaField("model", "STRING"),
    bigquery.SchemaField("extracted_at", "TIMESTAMP"),
]


class Command(BaseCommand):
    help = "청년정책 자격 조건을 Gemini 로 구조화해 BigQuery policy_requirements 에 적재한다."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=None, help="앞에서 N개만 처리")
        parser.add_argument("--workers", type=int, default=4, help="동시 Gemini 호출 수")
        parser.add_argument("--dry-run", action="store_true", help="적재하지 않고 결과만 출력")
        parser.add_argument("--ids", nargs="*", default=None, help="이 정책 ID 만 (--dry-run 용)")

    def handle(self, *args, limit, workers, dry_run, ids, **options):
        if ids and not dry_run:
            raise CommandError("--ids 는 --dry-run 과 함께만 쓴다 (적재는 전체를 덮어쓴다)")
        docs = [d for d in load_policies() if not ids or d.policy_id in ids][:limit]
        self.stdout.write(f"정책 {len(docs)}개 구조화 시작 (모델 {settings.VERTEX_MODEL})")
        batches = [
            docs[i : i + policy_rules.BATCH] for i in range(0, len(docs), policy_rules.BATCH)
        ]
        found, failures = {}, []
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(extract_retrying, batch): batch for batch in batches}
            for future in as_completed(futures):
                batch = futures[future]
                try:
                    found |= future.result()
                except LLMError as exc:
                    failures += [(d.name, str(exc)[:120]) for d in batch]
        missed = [d for d in docs if d.policy_id not in found and d.name not in dict(failures)]
        failures += [(d.name, "응답에 없음") for d in missed]

        now = datetime.now(UTC).isoformat()
        rows = [
            {
                "policy_id": d.policy_id,
                "name": d.name,
                "requirements": found[d.policy_id].model_dump_json(),
                "model": settings.VERTEX_MODEL,
                "extracted_at": now,
            }
            for d in docs
            if d.policy_id in found
        ]
        if dry_run:
            for row in rows:
                self.stdout.write(f"{row['name']}: {row['requirements']}")
        else:
            load(rows)
            self.stdout.write(f"{table_id(REQUIREMENTS_TABLE)} 에 {len(rows)}행 적재")

        reqs = list(found.values())
        stats = Counter()
        for r in reqs:
            stats["혼인"] += r.marital != "any"
            stats["부모와 따로"] += r.living_apart
            stats["공공임대"] += r.public_rental != "any"
            stats["고용"] += r.employment != "any"
            stats["지역"] += r.region is not None
            stats["중위소득"] += r.median_income_limit is not None
            stats["본인 소득"] += r.personal_income_limit is not None
            stats["나머지 조건 있음"] += bool(r.other_conditions)
        self.stdout.write(
            f"성공 {len(rows)} / 실패 {len(failures)} / "
            + json.dumps(dict(stats), ensure_ascii=False)
        )
        for name, error in failures:
            self.stderr.write(f"  실패: {name}: {error}")


def extract_retrying(batch: list[PolicyDoc]) -> dict:
    """배치 하나를 구조화한다. 실패하면 한 번 더 (그래도 실패하면 LLMError)."""
    try:
        return policy_rules.extract(batch)
    except LLMError:
        return policy_rules.extract(batch)


def load_policies() -> list[PolicyDoc]:
    rows = query(
        f"""
        SELECT {POLICY_BASE_COLUMNS}, 0.0 AS distance
        FROM `{table_id(POLICY_TABLE)}` AS p
        WHERE p.is_active
        ORDER BY p.policy_id
        """
    )
    return [PolicyDoc(**r) for r in rows]


def load(rows: list[dict[str, Any]]) -> None:
    job = get_client().load_table_from_json(
        rows,
        table_id(REQUIREMENTS_TABLE),
        job_config=bigquery.LoadJobConfig(
            schema=BQ_SCHEMA, write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE
        ),
    )
    job.result()
