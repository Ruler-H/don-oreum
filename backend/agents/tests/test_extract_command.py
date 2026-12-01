"""우대 조건 구조화 배치 테스트. Gemini·BigQuery 는 mock 한다."""

import json
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command

from agents.management.commands import extract_saving_conditions as cmd
from agents.schemas import ConditionType, ExtractedCondition

PRODUCT = {
    "fin_co_no": "0010001",
    "product_code": "A",
    "dcls_month": "202611",
    "bank_name": "농협은행",
    "product_name": "NH1934\n월복리적금",
    "join_member": "만19세~만34세",
    "spcl_cnd": "1. 급여실적 1.0%p (①/② 중복 불가) ① 급여이체 ② 개인사업자 2. 마케팅 동의 0.2%p",
    "etc_note": "매회 1만원 이상, 월 50만원 이내",
    "max_limit": 500_000,
    "base_rate": 2.75,
    "max_rate": 3.95,
    "bonus_gap": 1.2,
    "terms": [12, 24],
}
T = ConditionType


def cond(kind, desc, bonus, group=None):
    return ExtractedCondition(
        condition_type=kind, description=desc, rate_bonus=bonus, exclusive_group=group
    )


EXTRACTED = cmd.ExtractResult(
    monthly_min=10_000,
    monthly_max=500_000,
    terms_months=[12, 24],
    conditions=[
        cond(T.SALARY_TRANSFER, "급여이체", 1.0, "salary"),
        cond(T.OTHER, "개인사업자 계좌", 1.0, "salary"),
        cond(T.MARKETING_CONSENT, "마케팅 동의", 0.2),
    ],
)


def test_상품_하나를_테이블_행으로_만들고_공시_금리와_대조값을_남긴다():
    with patch.object(cmd, "generate_json", return_value=EXTRACTED) as llm:
        row = cmd.extract(PRODUCT)

    assert llm.call_args.kwargs["temperature"] == 0
    assert "급여실적" in llm.call_args.args[0]
    assert row["product_name"] == "NH1934 월복리적금"
    assert row["monthly_max"] == 500_000
    assert row["conditions"][0]["condition_type"] == "salary_transfer"
    assert row["bonus_total"] == 1.2  # 중복 불가 그룹은 하나만: 1.0 + 0.2
    assert row["source_bonus_gap"] == 1.2


def test_dry_run_은_적재하지_않고_불일치를_보고한다():
    off = {**PRODUCT, "product_code": "B", "bonus_gap": 2.0}
    out = StringIO()
    with (
        patch.object(cmd, "load_products", return_value=[PRODUCT, off]),
        patch.object(cmd, "generate_json", return_value=EXTRACTED),
        patch.object(cmd, "load") as load,
    ):
        call_command("extract_saving_conditions", "--dry-run", "--workers", "1", stdout=out)

    load.assert_not_called()
    text = out.getvalue()
    assert "성공 2 / 실패 0" in text
    assert "우대 합계 불일치 1" in text
    rows = json.loads(text[text.index("[") : text.rindex("]") + 1])
    assert [r["product_code"] for r in rows] == ["A", "B"]


def test_적재는_덮어쓰기로_한다():
    with patch.object(cmd, "get_client") as client:
        cmd.load([{"fin_co_no": "1", "product_code": "A"}])

    config = client.return_value.load_table_from_json.call_args.kwargs["job_config"]
    assert config.write_disposition == "WRITE_TRUNCATE"
    assert client.return_value.load_table_from_json.call_args.args[1].endswith(".saving_conditions")
