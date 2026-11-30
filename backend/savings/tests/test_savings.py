from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from google.api_core.exceptions import ServiceUnavailable

URL = reverse("api-1.0.0:savings-list")

ROW = {
    "fin_co_no": "0010001",
    "product_code": "WR0001",
    "bank_name": "제주은행",
    "product_name": "MZ 플랜적금",
    "join_way": "스마트폰",
    "special_condition": "급여이체 시 우대",
    "max_limit": None,
    "save_term_months": 12,
    "rate_type": "단리",
    "reserve_type": "자유적립식",
    "base_rate": 3.0,
    "max_rate": 5.5,
}


@pytest.fixture
def logged_in(client):
    user = get_user_model().objects.create_user(username="tester", password="pw")
    client.force_login(user)
    return client


@pytest.mark.django_db
def test_기간별_적금을_서비스_결과_순서대로_반환한다(logged_in):
    lower = {**ROW, "product_code": "WR0002", "max_rate": 4.0}
    with patch("savings.services.query", return_value=[ROW, lower]) as query:
        response = logged_in.get(URL, {"months": 12})

    assert response.status_code == 200
    assert response.json() == [ROW, lower]
    sql, params = query.call_args.args
    assert params == {"months": 12}
    assert "test-project.don_oreum.saving_products" in sql
    assert "test-project.don_oreum.saving_options" in sql
    assert "ORDER BY max_rate DESC" in sql


@pytest.mark.django_db
def test_months_를_생략하면_12개월로_조회한다(logged_in):
    with patch("savings.services.query", return_value=[]) as query:
        response = logged_in.get(URL)

    assert response.status_code == 200
    assert response.json() == []
    assert query.call_args.args[1] == {"months": 12}


@pytest.mark.django_db
def test_로그인하지_않으면_401(client):
    with patch("savings.services.query") as query:
        response = client.get(URL, {"months": 12})

    assert response.status_code == 401
    query.assert_not_called()


@pytest.mark.django_db
@pytest.mark.parametrize("months", ["0", "121", "abc"])
def test_잘못된_months_는_422(logged_in, months):
    with patch("savings.services.query") as query:
        response = logged_in.get(URL, {"months": months})

    assert response.status_code == 422
    query.assert_not_called()


@pytest.mark.django_db
def test_BigQuery_오류는_502(logged_in):
    with patch("savings.services.query", side_effect=ServiceUnavailable("down")):
        response = logged_in.get(URL, {"months": 12})

    assert response.status_code == 502
