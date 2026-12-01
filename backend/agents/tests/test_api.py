"""GET /api/users/{user_id}/analysis 와 오케스트레이터 테스트. BigQuery·Gemini 는 mock 한다."""

from unittest.mock import patch

import pytest
from django.core.cache import cache
from django.urls import reverse
from google.api_core.exceptions import ServiceUnavailable

from agents import services
from agents.schemas import ProductComparison, SavingsGoal
from agents.tests.test_spending import GOOD, LEAKS, PROFILE, SUMMARY

GOAL = SavingsGoal(description="1년 안에 비상금 1,000만 원", target_amount=10_000_000, months=12)
COMPARISON = ProductComparison(monthly_deposit=600_000, term_months=12, candidates=[])


def url(user_id="u001"):
    return reverse("api-1.0.0:user-analysis", kwargs={"user_id": user_id})


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def mocked():
    """도구(BigQuery)·Gemini·상품 검색을 mock 한 상태."""
    with (
        patch.object(services.tools, "get_user_profile", return_value=PROFILE) as profile,
        patch.object(services.tools, "get_savings_goal", return_value=GOAL) as goal,
        patch.object(services.tools, "get_monthly_spending", return_value=SUMMARY) as summary,
        patch.object(services.tools, "find_leaks", return_value=LEAKS) as leaks,
        patch("agents.spending.generate_json", return_value=GOOD),
        patch.object(services.products, "compare_products", return_value=COMPARISON) as compare,
    ):
        yield {
            "profile": profile,
            "goal": goal,
            "summary": summary,
            "leaks": leaks,
            "compare": compare,
        }


@pytest.mark.django_db
def test_로그인_없이_지출_분석과_상품_비교를_돌려준다(client, mocked):
    response = client.get(url())

    assert response.status_code == 200
    body = response.json()
    assert body["profile"]["nickname"] == "하늘"
    assert body["goal"]["target_amount"] == 10_000_000
    assert body["spending"]["savings_capacity"] == 330_000
    assert body["spending"]["summary"].startswith("최근 3개월")
    assert body["spending"]["leaks"][0]["tip"] == "줄이면 16만 7,000원"
    assert body["products"]["monthly_deposit"] == 600_000
    mocked["summary"].assert_called_once_with("u001", 3)
    mocked["leaks"].assert_called_once_with("u001", 3)


@pytest.mark.django_db
def test_목표를_쿼리로_바꿀_수_있다(client, mocked):
    response = client.get(url(), {"goal_amount": 5_000_000, "goal_months": 24, "months": 2})

    assert response.status_code == 200
    goal = mocked["compare"].call_args.args[1]
    assert (goal.target_amount, goal.months) == (5_000_000, 24)
    assert response.json()["goal"]["description"] == "24개월 동안 5,000,000원 모으기"
    mocked["summary"].assert_called_once_with("u001", 2)


@pytest.mark.django_db
def test_같은_요청은_캐시에서_돌려준다(client, mocked):
    first = client.get(url()).json()
    second = client.get(url()).json()

    assert first == second
    assert mocked["compare"].call_count == 1
    assert client.get(url(), {"goal_months": 24}).status_code == 200
    assert mocked["compare"].call_count == 2  # 다른 목표는 새로 계산


@pytest.mark.django_db
def test_없는_사용자는_404(client, mocked):
    mocked["profile"].side_effect = LookupError("없음")

    response = client.get(url("nobody"))

    assert response.status_code == 404


@pytest.mark.django_db
@pytest.mark.parametrize(
    "params", [{"months": 0}, {"months": 13}, {"goal_amount": 0}, {"goal_months": 121}]
)
def test_잘못된_쿼리는_422(client, mocked, params):
    response = client.get(url(), params)

    assert response.status_code == 422
    mocked["profile"].assert_not_called()


@pytest.mark.django_db
def test_BigQuery_오류는_502(client, mocked):
    mocked["summary"].side_effect = ServiceUnavailable("down")

    response = client.get(url())

    assert response.status_code == 502


def test_목표_일부만_바꾸면_나머지는_저장된_목표를_쓴다():
    goal = services._override_goal(GOAL, None, 24)

    assert (goal.target_amount, goal.months) == (10_000_000, 24)
    assert services._override_goal(GOAL, None, None) is GOAL


@pytest.mark.django_db
def test_Gemini_가_실패한_결과는_캐시하지_않는다(client, mocked):
    from agents.llm import LLMError

    with patch("agents.spending.generate_json", side_effect=LLMError("down")):
        first = client.get(url()).json()
    second = client.get(url()).json()

    assert first["spending"]["ai_explained"] is False
    assert second["spending"]["ai_explained"] is True
    assert mocked["compare"].call_count == 2
