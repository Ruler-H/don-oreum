from unittest.mock import patch

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from core import bigquery as bq


@pytest.mark.django_db
def test_health_은_로그인_없이_ok_를_반환한다():
    response = APIClient().get(reverse("health"))

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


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
