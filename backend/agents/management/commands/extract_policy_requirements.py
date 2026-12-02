"""청년정책 자격 조건 구조화 배치.

진행 중인 정책마다 원문을 Gemini 로 한 번 읽어 자격 조건(혼인·주거·고용·지역·소득과
프로필로 알 수 없는 나머지 조건)을 뽑아 policy_requirements 에 적재한다.
요청 때는 이 결과를 프로필과 코드로 비교해 판정한다 (agents.policy_rules).

    pdm run python manage.py extract_policy_requirements             # 전부 다시 추출해 교체
    pdm run python manage.py extract_policy_requirements --changed-only   # 원문이 바뀐 정책만
    pdm run python manage.py extract_policy_requirements --limit 6 --dry-run   # 6개만 출력

정기 갱신은 refresh_data 가 바뀐 정책만 추출한다 (agents.refresh).
"""

import json
from collections import Counter

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from google.cloud import bigquery

from agents import refresh
from agents.schemas import PolicyDoc
from agents.tools import POLICY_BASE_COLUMNS, POLICY_TABLE, REQUIREMENTS_TABLE
from core.bigquery import query, table_id

BQ_SCHEMA = [
    bigquery.SchemaField("policy_id", "STRING", mode="REQUIRED"),
    bigquery.SchemaField("name", "STRING"),
    bigquery.SchemaField("requirements", "STRING", description="PolicyRequirements JSON"),
    bigquery.SchemaField("model", "STRING"),
    bigquery.SchemaField("extracted_at", "TIMESTAMP"),
    bigquery.SchemaField(
        "source_hash", "STRING", description="원문·추출 지시문·모델 해시 (바뀐 것만 다시)"
    ),
]


class Command(BaseCommand):
    help = "청년정책 자격 조건을 Gemini 로 구조화해 BigQuery policy_requirements 에 적재한다."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=None, help="앞에서 N개만 (--dry-run 용)")
        parser.add_argument("--workers", type=int, default=4, help="동시 Gemini 호출 수")
        parser.add_argument("--dry-run", action="store_true", help="적재하지 않고 결과만 출력")
        parser.add_argument("--ids", nargs="*", default=None, help="이 정책 ID 만 (--dry-run 용)")
        parser.add_argument(
            "--changed-only", action="store_true", help="원문이 바뀐 정책만 (기본은 전부 다시)"
        )

    def handle(self, *args, limit, workers, dry_run, ids, changed_only, **options):
        if (ids or limit) and not dry_run:
            raise CommandError("--ids·--limit 은 --dry-run 과 함께만 쓴다 (적재는 전체를 바꾼다)")
        self.stdout.write(f"정책 자격 조건 구조화 (모델 {settings.VERTEX_MODEL})")
        if not dry_run:
            result = refresh.refresh_requirements(
                refresh.load_policy_rows(), force=not changed_only, workers=workers
            )
            self.stdout.write(f"{table_id(REQUIREMENTS_TABLE)}: {result.line()}")
            return

        docs = [d for d in load_policies() if not ids or d.policy_id in ids][:limit]
        found, failures = refresh.extract_requirements(docs, workers)
        for d in docs:
            if d.policy_id in found:
                self.stdout.write(f"{d.name}: {found[d.policy_id].model_dump_json()}")
        stats = Counter()
        for r in found.values():
            stats["혼인"] += r.marital != "any"
            stats["부모와 따로"] += r.living_apart
            stats["공공임대"] += r.public_rental != "any"
            stats["고용"] += r.employment != "any"
            stats["지역"] += r.region is not None
            stats["중위소득"] += r.median_income_limit is not None
            stats["본인 소득"] += r.personal_income_limit is not None
            stats["나머지 조건 있음"] += bool(r.other_conditions)
        self.stdout.write(
            f"성공 {len(found)} / 실패 {len(failures)} / "
            + json.dumps(dict(stats), ensure_ascii=False)
        )
        for name in failures:
            self.stderr.write(f"  실패: {name}")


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
