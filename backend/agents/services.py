"""오케스트레이터 (1단계): 지출 분석 → 상품 비교.

혜택 탐색·플래너·가드레일이 생기면 docs/architecture.md 의 흐름대로 이어 붙인다.
"""

from concurrent.futures import ThreadPoolExecutor

from django.conf import settings
from django.core.cache import cache

from agents import products, spending, tools
from agents.schemas import Contract, ProductComparison, SavingsGoal, SpendingAnalysis, UserProfile

# 같은 요청은 이 시간 동안 재사용 (Gemini 지연·쿼터 대응). 기본 10분, 시연 날에는
# infra/demo-day.sh up 이 12시간으로 늘린다. 세 사람 기본 계획은 늘 12시간 고정
# (settings.PERSONA_PLAN_CACHE_SECONDS, orchestrator.cache_seconds)
CACHE_SECONDS = settings.PLAN_CACHE_SECONDS


class UserAnalysis(Contract):
    """GET /api/users/{user_id}/analysis 응답."""

    profile: UserProfile
    goal: SavingsGoal
    spending: SpendingAnalysis
    products: ProductComparison


def analyze_user(
    user_id: str,
    *,
    months: int = tools.DEFAULT_MONTHS,
    goal_amount: int | None = None,
    goal_months: int | None = None,
) -> UserAnalysis:
    """사용자 지출을 분석하고 저축 목표에 맞는 적금을 추천한다.

    goal_amount·goal_months 를 주면 사용자가 정해 둔 목표 대신 쓴다.
    """
    key = f"agents:analysis:{user_id}:{months}:{goal_amount}:{goal_months}"
    if cached := cache.get(key):
        return UserAnalysis.model_validate_json(cached)

    # BigQuery 조회 4개는 서로 독립이라 동시에 보낸다 (서울 ↔ US 왕복 지연을 겹친다)
    with ThreadPoolExecutor(max_workers=4) as pool:
        profile_f = pool.submit(tools.get_user_profile, user_id)
        goal_f = pool.submit(tools.get_savings_goal, user_id)
        summary_f = pool.submit(tools.get_monthly_spending, user_id, months)
        leaks_f = pool.submit(tools.find_leaks, user_id, months)
        profile, saved_goal = profile_f.result(), goal_f.result()
        summary, leaks = summary_f.result(), leaks_f.result()

    goal = override_goal(saved_goal, goal_amount, goal_months)
    analysis = spending.explain(profile, summary, leaks)
    comparison = products.compare_products(profile, goal, analysis)

    result = UserAnalysis(profile=profile, goal=goal, spending=analysis, products=comparison)
    # Gemini 가 실패해 템플릿으로 대체된 결과는 캐시하지 않는다 (다음 요청에서 다시 시도)
    if analysis.ai_explained and (comparison.ai_explained or not comparison.candidates):
        cache.set(key, result.model_dump_json(), CACHE_SECONDS)
    return result


def override_goal(goal: SavingsGoal, target_amount: int | None, months: int | None) -> SavingsGoal:
    if target_amount is None and months is None:
        return goal
    target = target_amount or goal.target_amount
    period = months or goal.months
    return SavingsGoal(
        description=f"{period}개월 동안 {target:,}원 모으기",
        target_amount=target,
        months=period,
    )
