"""데이터 갱신 배치 테스트 (agents.refresh, refresh_data). BigQuery·Gemini·외부 API 는 mock 한다."""

import json
from io import StringIO
from unittest.mock import MagicMock, patch

import pytest
import requests
from django.core.management import CommandError, call_command

from agents import refresh
from agents.llm import LLMError
from agents.management.commands import extract_saving_conditions as conditions_cmd
from agents.management.commands import ingest_saving_products as fss
from agents.management.commands import ingest_youth_policies as ingest
from agents.schemas import BenefitType, PolicyRequirements
from agents.tests.test_ingest_youth_policies import policy


def row(name: str, **changes) -> dict:
    return {**ingest.to_row(policy(name, "50110")), **changes}


# ---------------------------------------------------------------------------
# 공통: 해시 · 원자적 교체
# ---------------------------------------------------------------------------


def test_해시는_키_순서와_상관없이_같은_값이면_같다():
    assert refresh.content_hash({"a": 1, "b": [1, 2]}) == refresh.content_hash(
        {"b": [1, 2], "a": 1}
    )
    assert refresh.content_hash({"a": 1}) != refresh.content_hash({"a": 2})


def test_정책_해시는_적재_시각이_바뀌어도_같고_원문이_바뀌면_다르다():
    a = row("제주 월세")
    assert refresh.policy_hash(a) == refresh.policy_hash({**a, "ingested_at": "2099-01-01"})
    assert refresh.policy_hash(a) != refresh.policy_hash({**a, "support": "월 30만 원"})


def test_교체는_임시_표에_적재한_뒤_복사_한_번으로_한다():
    with patch.object(refresh, "get_client") as client:
        refresh.replace_table("youth_policies", [{"policy_id": "P"}], ingest.BQ_SCHEMA, previous=1)

    c = client.return_value
    assert c.load_table_from_json.call_args.args[1].endswith(".youth_policies__staging")
    staging, target = c.copy_table.call_args.args
    assert staging.endswith(".youth_policies__staging") and target.endswith(".youth_policies")
    assert c.copy_table.call_args.kwargs["job_config"].write_disposition == "WRITE_TRUNCATE"
    c.delete_table.assert_called_once()


@pytest.mark.parametrize(("rows", "previous"), [([], 10), ([{"policy_id": "P"}] * 6, 10)])
def test_새_행이_없거나_크게_줄면_바꾸지_않는다(rows, previous):
    with patch.object(refresh, "get_client") as client, pytest.raises(refresh.RefreshError):
        refresh.replace_table("youth_policies", rows, ingest.BQ_SCHEMA, previous=previous)
    client.return_value.copy_table.assert_not_called()


def test_조회_결과의_날짜는_다시_적재할_수_있게_문자열로():
    from datetime import UTC, date, datetime

    got = refresh._jsonable({"d": date(2026, 12, 1), "t": datetime(2026, 12, 1, tzinfo=UTC)})
    assert got == {"d": "2026-12-01", "t": "2026-12-01T00:00:00+00:00"}


# ---------------------------------------------------------------------------
# 정책: 바뀐 것만 임베딩·추출
# ---------------------------------------------------------------------------


def test_임베딩은_원문이_바뀌거나_새로_생긴_정책만_다시_한다(settings):
    same, changed, new = row("그대로"), row("바뀜"), row("새 정책")
    old = {
        "P-그대로": {
            "policy_id": "P-그대로",
            "embedding": [0.1],
            "model": settings.EMBEDDING_MODEL,
            "source_hash": refresh.policy_hash(same),
        },
        "P-바뀜": {
            "policy_id": "P-바뀜",
            "embedding": [0.2],
            "model": settings.EMBEDDING_MODEL,
            "source_hash": "예전 해시",
        },
        "P-끝남": {"policy_id": "P-끝남", "model": settings.EMBEDDING_MODEL, "source_hash": "x"},
    }
    with (
        patch.object(refresh, "existing", return_value=old),
        patch.object(refresh, "embed", return_value=[[0.3], [0.4]]) as embed,
        patch.object(refresh, "replace_table") as replace,
    ):
        result = refresh.refresh_embeddings([same, changed, new])

    assert len(embed.call_args.args[0]) == 2  # 바뀐 것·새 것만
    rows = {r["policy_id"]: r for r in replace.call_args.args[1]}
    assert set(rows) == {"P-그대로", "P-바뀜", "P-새 정책"}  # 끝난 정책은 빠진다
    assert rows["P-그대로"]["embedding"] == [0.1]
    assert rows["P-바뀜"]["source_hash"] == refresh.policy_hash(changed)
    assert (result.updated, result.reused) == (2, 1)


def test_임베딩_모델이_바뀌면_전부_다시_한다():
    same = row("그대로")
    old = {"P-그대로": {"model": "예전 모델", "source_hash": refresh.policy_hash(same)}}
    with (
        patch.object(refresh, "existing", return_value=old),
        patch.object(refresh, "embed", return_value=[[0.3]]) as embed,
        patch.object(refresh, "replace_table"),
    ):
        refresh.refresh_embeddings([same])
    embed.assert_called_once()


REQ = PolicyRequirements(benefit_type=BenefitType.HOUSING)


def test_자격_조건은_바뀐_진행_중_정책만_추출하고_실패하면_이전_결과를_남긴다():
    same, changed, failing = row("그대로"), row("바뀜"), row("실패")
    ended = row("끝남", is_active=False)
    old = {
        "P-그대로": {"policy_id": "P-그대로", "source_hash": refresh.requirements_hash(same)},
        "P-실패": {"policy_id": "P-실패", "source_hash": "예전", "requirements": "{}"},
    }
    with (
        patch.object(refresh, "existing", return_value=old),
        patch.object(
            refresh, "extract_requirements", return_value=({"P-바뀜": REQ}, ["실패"])
        ) as extract,
        patch.object(refresh, "replace_table") as replace,
    ):
        result = refresh.refresh_requirements([same, changed, failing, ended])

    docs = extract.call_args.args[0]
    assert [d.policy_id for d in docs] == ["P-바뀜", "P-실패"]  # 끝난 정책·그대로인 정책은 빼고
    rows = {r["policy_id"]: r for r in replace.call_args.args[1]}
    assert set(rows) == {"P-그대로", "P-바뀜", "P-실패"}
    assert rows["P-실패"]["source_hash"] == "예전"  # 다음에 다시 시도
    assert rows["P-바뀜"]["source_hash"] == refresh.requirements_hash(changed)
    assert (result.updated, result.reused, result.failed) == (1, 1, ["실패"])


def test_추출_지시문을_고치면_자격_조건_해시가_바뀐다():
    r = row("정책")
    before = refresh.requirements_hash(r)
    with patch.object(refresh.policy_rules, "SYSTEM", "새 지시문"):
        assert refresh.requirements_hash(r) != before


def test_추출은_Gemini_실패를_한_번_더_시도한다():
    docs = [refresh._doc(row("정책"))]
    with patch.object(
        refresh.policy_rules, "extract", side_effect=[LLMError("x"), {"P-정책": REQ}]
    ) as extract:
        found, failed = refresh.extract_requirements(docs, workers=1)
    assert (list(found), failed, extract.call_count) == (["P-정책"], [], 2)


# ---------------------------------------------------------------------------
# 적금: 공시월이 바뀔 때만, 금리 표 → 상품 표 순서로
# ---------------------------------------------------------------------------

BASE = [{"dcls_month": "202612", "fin_co_no": "1", "fin_prdt_cd": "A", "max_limit": "500000"}]
OPTIONS = [{"dcls_month": "202612", "fin_co_no": "1", "fin_prdt_cd": "A", "save_trm": "12"}]


def test_공시월이_그대로면_적금은_건너뛴다():
    with (
        patch.object(fss, "fetch_all", return_value=(BASE, OPTIONS)),
        patch.object(refresh, "latest_month", return_value="202612"),
        patch.object(refresh, "replace_table") as replace,
    ):
        result = refresh.refresh_saving_products("key", ["020000"])
    replace.assert_not_called()
    assert "202612 그대로" in result.line()


def test_새_공시월이면_금리_표_먼저_상품_표_나중에_직전_공시월과_함께_바꾼다():
    previous = [{"dcls_month": "202611", "fin_co_no": "1", "fin_prdt_cd": "A"}]
    with (
        patch.object(fss, "fetch_all", return_value=(BASE, OPTIONS)),
        patch.object(refresh, "latest_month", return_value="202611"),
        patch.object(refresh, "row_count", return_value=1),
        patch.object(refresh, "_month_rows", return_value=previous),
        patch.object(refresh, "replace_table") as replace,
    ):
        result = refresh.refresh_saving_products("key", ["020000"])

    names = [c.args[0] for c in replace.call_args_list]
    assert names == ["saving_options", "saving_products"]
    products = replace.call_args_list[1].args[1]
    assert [p["dcls_month"] for p in products] == ["202612", "202611"]
    assert products[0]["max_limit"] == 500_000  # 타입 정리
    assert "202611 → 202612" in result.line()


PRODUCT = {
    "fin_co_no": "1",
    "product_code": "A",
    "dcls_month": "202612",
    "bank_name": "농협은행",
    "product_name": "적금",
    "join_member": "누구나",
    "spcl_cnd": "급여이체 0.5%p",
    "etc_note": None,
    "max_limit": 500_000,
    "base_rate": 3.0,
    "max_rate": 3.5,
    "bonus_gap": 0.5,
    "terms": [12],
}


def test_우대_조건은_원문이_같으면_이전_추출을_쓰고_공시월만_새로():
    changed = {**PRODUCT, "product_code": "B", "spcl_cnd": "카드 0.3%p"}
    old = {
        "A": {
            "fin_co_no": "1",
            "product_code": "A",
            "dcls_month": "202611",
            "conditions": [{"condition_type": "salary_transfer"}],
            "source_hash": refresh.conditions_hash(PRODUCT),
        }
    }
    extracted = {"fin_co_no": "1", "product_code": "B", "conditions": []}
    with (
        patch.object(conditions_cmd, "load_products", return_value=[PRODUCT, changed]),
        patch.object(refresh, "existing", return_value=old),
        patch.object(conditions_cmd, "extract", return_value=extracted) as extract,
        patch.object(refresh, "replace_table") as replace,
    ):
        result = refresh.refresh_saving_conditions(workers=1)

    extract.assert_called_once()
    rows = {r["product_code"]: r for r in replace.call_args.args[1]}
    assert rows["A"]["dcls_month"] == "202612"
    assert rows["A"]["conditions"] == [{"condition_type": "salary_transfer"}]
    assert rows["B"]["source_hash"] == refresh.conditions_hash(changed)
    assert (result.updated, result.reused) == (1, 1)


def test_금감원_오류_메시지에_인증키를_남기지_않는다():
    error = requests.ConnectionError("https://finlife.fss.or.kr/...?auth=SECRET")
    with patch.object(fss.requests, "get", side_effect=error), pytest.raises(CommandError) as exc:
        fss.fetch_group("SECRET", "020000")
    assert "SECRET" not in str(exc.value)


# ---------------------------------------------------------------------------
# refresh_data 명령 · 페르소나 확인
# ---------------------------------------------------------------------------


@pytest.fixture
def keys(settings):
    settings.YOUTH_API_KEY = "youth"
    settings.FSS_API_KEY = "fss"


def test_한_번에_정책과_적금을_갱신하고_적금이_그대로면_우대_조건은_건너뛴다(keys):
    step = refresh.StepResult("단계", total=1)
    out = StringIO()
    with (
        patch.object(refresh, "refresh_policies", return_value=([], step)) as policies,
        patch.object(refresh, "refresh_embeddings", return_value=step),
        patch.object(refresh, "refresh_requirements", return_value=step),
        patch.object(
            refresh,
            "refresh_saving_products",
            return_value=refresh.StepResult("적금 수집", skipped="공시월 202612 그대로"),
        ),
        patch.object(refresh, "refresh_saving_conditions") as conditions,
        patch.object(refresh, "persona_changes", return_value=[]),
    ):
        call_command("refresh_data", stdout=out)

    policies.assert_called_once()
    conditions.assert_not_called()
    assert "적금 수집: 건너뜀" in out.getvalue()
    assert "시연용 스냅샷과 같아요" in out.getvalue()


def test_수집_이상이면_실패로_끝나고_확인도_하지_않는다(keys):
    with (
        patch.object(refresh, "refresh_policies", side_effect=refresh.RefreshError("크게 줄어")),
        patch.object(refresh, "persona_changes") as check,
        pytest.raises(CommandError, match="이전 데이터 유지"),
    ):
        call_command("refresh_data", "--only", "policies")
    check.assert_not_called()


def test_스냅샷과_달라진_혜택_판정과_추천_적금을_알린다(tmp_path, settings):
    settings.DEMO_SNAPSHOT_DIR = str(tmp_path)
    snapshot = {
        "benefits": {"benefits": [{"name": "청년월세", "eligibility": "needs_check"}]},
        "products": {"recommended_product_code": "A"},
    }
    (tmp_path / "u001.json").write_text(json.dumps(snapshot), encoding="utf-8")
    benefit = MagicMock()
    benefit.name, benefit.eligibility.value = "청년월세", "eligible"
    plan = MagicMock()
    plan.benefits.benefits = [benefit]
    plan.products.recommended_product_code = "B"

    async def run_plan(uid, use_cache):
        return plan

    with patch("agents.orchestrator.run_plan", side_effect=run_plan):
        changes = refresh.persona_changes(["u001"])

    assert changes == [
        "u001 혜택 청년월세: needs_check → eligible",
        "u001 추천 적금: A → B",
    ]


def test_기준선은_다시_추출하지_않고_지금_결과에_해시만_채운다():
    policy_row = row("정책")
    product = {**PRODUCT}
    tables = {
        "youth_policy_embeddings": {"P-정책": {"policy_id": "P-정책", "embedding": [0.1]}},
        "policy_requirements": {
            "P-정책": {"policy_id": "P-정책"},
            "P-끝남": {"policy_id": "P-끝남"},
        },
        "saving_conditions": {"A": {"product_code": "A", "conditions": []}},
    }
    with (
        patch.object(refresh, "load_policy_rows", return_value=[policy_row]),
        patch.object(conditions_cmd, "load_products", return_value=[product]),
        patch.object(refresh, "existing", side_effect=lambda name, key, cols: tables[name]),
        patch.object(refresh, "force_replace") as replace,
        patch.object(refresh, "embed") as embed,
        patch.object(refresh, "extract_requirements") as extract,
    ):
        results = refresh.baseline()

    embed.assert_not_called()
    extract.assert_not_called()
    written = {
        c.args[0]: {r.get("policy_id") or r["product_code"]: r for r in c.args[1]}
        for c in replace.call_args_list
    }
    assert written["youth_policy_embeddings"]["P-정책"]["source_hash"] == refresh.policy_hash(
        policy_row
    )
    assert written["policy_requirements"]["P-정책"]["source_hash"] == refresh.requirements_hash(
        policy_row
    )
    assert written["policy_requirements"]["P-끝남"]["source_hash"] is None  # 원문 없으면 비움
    assert written["saving_conditions"]["A"]["source_hash"] == refresh.conditions_hash(product)
    assert [r.note for r in results] == ["해시 채움 1", "해시 채움 1", "해시 채움 1"]
