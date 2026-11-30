import datetime as dt
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest
from django.urls import reverse

from config.api import api
from core import bigquery as bq


@pytest.mark.django_db
def test_health_은_로그인_없이_ok_를_반환한다(client):
    response = client.get(reverse("api-1.0.0:health"))

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_api_기본_인증은_세션_로그인이다():
    # 새 엔드포인트가 auth 를 지정하지 않으면 로그인 필요가 기본값이어야 한다
    assert api.auth is not None


@pytest.mark.django_db
def test_openapi_스키마를_제공한다(client):
    response = client.get("/api/openapi.json")

    assert response.status_code == 200
    assert "/api/health" in response.json()["paths"]


def test_table_id_는_설정의_프로젝트와_데이터셋으로_만든다(settings):
    settings.GCP_PROJECT_ID = "my-project"
    settings.BQ_DATASET = "my_dataset"

    assert bq.table_id("saving_products") == "my-project.my_dataset.saving_products"


def test_get_client_는_설정한_프로젝트로_한_번만_생성한다(settings):
    settings.GCP_PROJECT_ID = "my-project"
    bq.get_client.cache_clear()

    with patch("core.bigquery.bigquery.Client") as client_cls:
        first = bq.get_client()
        second = bq.get_client()

    client_cls.assert_called_once_with(project="my-project")
    assert first is second
    bq.get_client.cache_clear()


def test_query_는_값을_파라미터로_바인딩하고_dict_로_반환한다(settings):
    settings.BQ_MAX_BYTES_BILLED = 12345
    row = MagicMock()
    row.items.return_value = [("fin_prdt_nm", "MZ 플랜적금"), ("rate", 3.5)]

    with patch.object(bq, "get_client") as get_client:
        get_client.return_value.query.return_value.result.return_value = [row]
        rows = bq.query(
            "SELECT * FROM t WHERE bank = @bank AND term IN UNNEST(@terms) AND rate > @rate",
            {"bank": "제주은행", "terms": [6, 12], "rate": Decimal("3.0")},
        )

    assert rows == [{"fin_prdt_nm": "MZ 플랜적금", "rate": 3.5}]
    job_config = get_client.return_value.query.call_args.kwargs["job_config"]
    assert job_config.maximum_bytes_billed == 12345
    params = {p.name: p for p in job_config.query_parameters}
    assert (params["bank"].type_, params["bank"].value) == ("STRING", "제주은행")
    assert (params["terms"].array_type, params["terms"].values) == ("INT64", [6, 12])
    assert params["rate"].type_ == "NUMERIC"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (True, "BOOL"),
        (1, "INT64"),
        (1.5, "FLOAT64"),
        (dt.datetime(2026, 1, 1, tzinfo=dt.UTC), "TIMESTAMP"),
        (dt.date(2026, 1, 1), "DATE"),
    ],
)
def test_파이썬_타입을_BigQuery_타입으로_변환한다(value, expected):
    assert bq._bq_type(value) == expected


def test_지원하지_않는_파라미터는_거부한다():
    with pytest.raises(TypeError):
        bq._bq_type(object())
    with pytest.raises(ValueError):
        bq._to_param("empty", [])
