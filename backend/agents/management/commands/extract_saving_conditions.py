"""적금 우대 조건 구조화 배치.

최신 공시월 적금 상품마다 spcl_cnd(우대 조건)·etc_note(기타)를 Gemini 로 한 번 읽어
월 납입 한도, 가입 기간, 우대 조건 목록(유형, 우대 금리, 기준)을 뽑아 saving_conditions 에 적재한다.

    pdm run python manage.py extract_saving_conditions            # 전부 다시 추출해 교체
    pdm run python manage.py extract_saving_conditions --changed-only   # 원문이 바뀐 상품만
    pdm run python manage.py extract_saving_conditions --limit 3 --dry-run   # 3개만 추출해 출력

추출 품질 확인: 모든 조건을 채웠을 때 우대 금리 합을 공시된 (최고 - 기본) 금리 차와 비교해
0.05%p 넘게 다르면 경고로 보여준다.
"""

import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from google.cloud import bigquery
from pydantic import Field

from agents import refresh
from agents.conditions import max_possible_bonus
from agents.llm import LLMError, generate_json
from agents.schemas import ConditionType, Contract, ExtractedCondition, SavingConditions
from agents.tools import CONDITIONS_TABLE
from core.bigquery import query, table_id

BONUS_TOLERANCE = 0.05

SYSTEM = f"""너는 적금 상품 설명서를 구조화하는 분석가다. 원문에 있는 내용만 쓰고 추측하지 않는다.

- monthly_min / monthly_max: 월 최소 납입액 / 월 납입 한도(원). 원문에 없으면 null.
  '1만원' → 10000, '50만원' → 500000.
- terms_months: 가입 가능 기간(개월) 목록. 원문에 없으면 공시 기간 목록을 그대로 쓴다.
- max_total_bonus: '우대금리 최대 연 2.0%p'처럼 우대 합계 상한이 있으면 그 값, 없으면 null.
- conditions: 우대 조건마다 하나씩.
  - condition_type: {", ".join(t.value for t in ConditionType)}
    salary_transfer=급여 이체, card_usage=카드 사용 실적,
    utility_auto_debit=공과금·통신비 등 자동이체 건수,
    savings_auto_transfer=이 적금 납입을 자동이체, marketing_consent=마케팅 동의,
    non_face_to_face=비대면·앱 가입, deposit_keeping=매월 납입·만기 유지·목표 달성,
    age=연령 조건, first_customer=신규·첫 거래, bank_product=청약·입출금 통장 등 다른 상품 보유,
    event=이벤트·기간 한정, other=그 밖의 조건 (특정 직군·졸업자 등)
  - rate_bonus: 그 조건의 우대 금리(%p). 기간별로 다르면 가장 큰 값을 쓰고 description 에 밝힌다.
  - required_amount: 금액 기준(원). 예: '급여 50만원 이상' → 500000, '카드 월 30만원 이상' → 300000.
  - required_count: 건수 기준. 예: '공과금 자동이체 2건 이상' → 2.
  - min_age / max_age: 연령 조건의 범위 (만 나이).
  - exclusive_group: '중복 적용 불가'인 조건끼리 같은 이름(예: "salary"). 아니면 null.
  - alternative_path: '신규고객 / 기존고객'처럼 고객이 둘 중 한 경로에만 해당하고 경로마다
    조건 묶음이 따로 있으면, 같은 경로 조건끼리 같은 이름(예: "new", "existing").
    모든 고객에게 공통인 조건은 null.
- 기본 금리 자체나 가입 대상 설명은 conditions 에 넣지 않는다."""


class ExtractResult(Contract):
    monthly_min: int | None = Field(default=None, ge=0)
    monthly_max: int | None = Field(default=None, ge=0)
    terms_months: list[int] = Field(default_factory=list)
    max_total_bonus: float | None = Field(default=None, ge=0, le=20)
    conditions: list[ExtractedCondition] = Field(default_factory=list)


BQ_SCHEMA = [
    bigquery.SchemaField("fin_co_no", "STRING", mode="REQUIRED"),
    bigquery.SchemaField("product_code", "STRING", mode="REQUIRED"),
    bigquery.SchemaField("dcls_month", "STRING"),
    bigquery.SchemaField("product_name", "STRING"),
    bigquery.SchemaField("monthly_min", "INT64"),
    bigquery.SchemaField("monthly_max", "INT64"),
    bigquery.SchemaField("terms_months", "INT64", mode="REPEATED"),
    bigquery.SchemaField("max_total_bonus", "FLOAT64"),
    bigquery.SchemaField(
        "conditions",
        "RECORD",
        mode="REPEATED",
        fields=[
            bigquery.SchemaField("condition_type", "STRING"),
            bigquery.SchemaField("description", "STRING"),
            bigquery.SchemaField("rate_bonus", "FLOAT64"),
            bigquery.SchemaField("required_amount", "INT64"),
            bigquery.SchemaField("required_count", "INT64"),
            bigquery.SchemaField("min_age", "INT64"),
            bigquery.SchemaField("max_age", "INT64"),
            bigquery.SchemaField("exclusive_group", "STRING"),
            bigquery.SchemaField("alternative_path", "STRING"),
        ],
    ),
    bigquery.SchemaField("bonus_total", "FLOAT64", description="모든 조건 충족 시 우대 합"),
    bigquery.SchemaField("source_bonus_gap", "FLOAT64", description="공시 최고-기본 금리 차"),
    bigquery.SchemaField("model", "STRING"),
    bigquery.SchemaField("extracted_at", "TIMESTAMP"),
    bigquery.SchemaField(
        "source_hash", "STRING", description="원문·추출 지시문·모델 해시 (바뀐 것만 다시)"
    ),
]


class Command(BaseCommand):
    help = "적금 우대 조건을 Gemini 로 구조화해 BigQuery saving_conditions 에 적재한다."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=None, help="앞에서 N개만 처리")
        parser.add_argument("--workers", type=int, default=4, help="동시 Gemini 호출 수")
        parser.add_argument("--dry-run", action="store_true", help="적재하지 않고 결과만 출력")
        parser.add_argument(
            "--changed-only", action="store_true", help="원문이 바뀐 상품만 (기본은 전부 다시)"
        )

    def handle(self, *args, limit, workers, dry_run, changed_only, **options):
        if not dry_run:
            if limit:
                raise CommandError("--limit 은 --dry-run 과 함께만 쓴다 (적재는 전체를 바꾼다)")
            self.stdout.write(f"적금 우대 조건 구조화 (모델 {settings.VERTEX_MODEL})")
            result = refresh.refresh_saving_conditions(force=not changed_only, workers=workers)
            self.stdout.write(f"{table_id(CONDITIONS_TABLE)}: {result.line()}")
            return
        products = load_products()[:limit]
        self.stdout.write(f"상품 {len(products)}개 추출 시작 (모델 {settings.VERTEX_MODEL})")

        rows, failures, mismatches = [], [], []
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(extract, p): p for p in products}
            for future in as_completed(futures):
                product = futures[future]
                try:
                    row = future.result()
                except LLMError as exc:
                    failures.append((product["product_name"], str(exc)[:120]))
                    continue
                rows.append(row)
                if abs(row["bonus_total"] - row["source_bonus_gap"]) > BONUS_TOLERANCE:
                    mismatches.append(row)

        rows.sort(key=lambda r: (r["fin_co_no"], r["product_code"]))
        self.stdout.write(json.dumps(rows, ensure_ascii=False, indent=2, default=str))

        conditions = sum(len(r["conditions"]) for r in rows)
        self.stdout.write(
            f"성공 {len(rows)} / 실패 {len(failures)} / 조건 {conditions}개 / "
            f"우대 합계 불일치 {len(mismatches)}"
        )
        for name, error in failures:
            self.stderr.write(f"  실패: {name}: {error}")
        for r in mismatches:
            self.stdout.write(
                f"  불일치: {r['product_name']} 추출 합 {r['bonus_total']} vs "
                f"공시 차 {r['source_bonus_gap']}"
            )


def load_products() -> list[dict[str, Any]]:
    products = table_id("saving_products")
    options = table_id("saving_options")
    return query(
        f"""
        SELECT p.fin_co_no, p.fin_prdt_cd AS product_code, p.dcls_month,
               p.kor_co_nm AS bank_name, p.fin_prdt_nm AS product_name,
               p.join_member, p.spcl_cnd, p.etc_note, p.max_limit,
               MIN(o.intr_rate) AS base_rate, MAX(o.intr_rate2) AS max_rate,
               ROUND(MAX(o.intr_rate2 - o.intr_rate), 2) AS bonus_gap,
               ARRAY_AGG(DISTINCT o.save_trm ORDER BY o.save_trm) AS terms
        FROM `{products}` AS p
        JOIN `{options}` AS o USING (fin_co_no, fin_prdt_cd, dcls_month)
        WHERE p.dcls_month = (SELECT MAX(dcls_month) FROM `{products}`)
        GROUP BY p.fin_co_no, p.fin_prdt_cd, p.dcls_month, p.kor_co_nm, p.fin_prdt_nm,
                 p.join_member, p.spcl_cnd, p.etc_note, p.max_limit
        ORDER BY p.fin_co_no, p.fin_prdt_cd
        """
    )


def extract(product: dict[str, Any]) -> dict[str, Any]:
    """상품 하나를 추출해 테이블 행으로 만든다. Gemini 실패는 LLMError."""
    prompt = json.dumps(
        {
            "은행": product["bank_name"],
            "상품명": product["product_name"],
            "가입 대상": product["join_member"],
            "우대 조건(spcl_cnd)": product["spcl_cnd"],
            "기타(etc_note)": product["etc_note"],
            "공시 최고 한도(원)": product["max_limit"],
            "공시 기본 금리(%)": product["base_rate"],
            "공시 최고 금리(%)": product["max_rate"],
            "공시 기간(개월)": product["terms"],
        },
        ensure_ascii=False,
        indent=2,
    )
    result = generate_json(prompt, ExtractResult, system=SYSTEM, temperature=0)
    saving = SavingConditions(
        fin_co_no=product["fin_co_no"],
        product_code=product["product_code"],
        **result.model_dump(),
    )
    return {
        **saving.model_dump(mode="json"),
        "dcls_month": product["dcls_month"],
        "product_name": " ".join(product["product_name"].split()),
        "bonus_total": max_possible_bonus(saving),
        "source_bonus_gap": product["bonus_gap"],
        "model": settings.VERTEX_MODEL,
        "extracted_at": datetime.now(UTC).isoformat(),
    }
