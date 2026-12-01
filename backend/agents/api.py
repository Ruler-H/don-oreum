from google.api_core.exceptions import GoogleAPIError
from ninja import Field, Query, Router, Schema
from ninja.errors import HttpError

from agents import services
from agents.services import UserAnalysis

router = Router(tags=["agents"])


class AnalysisQuery(Schema):
    months: int = Field(3, ge=1, le=12, description="분석할 최근 개월 수")
    goal_amount: int | None = Field(
        None, gt=0, description="목표 금액(원). 없으면 사용자 저축 목표"
    )
    goal_months: int | None = Field(None, ge=1, le=120, description="목표 기간(개월)")


# 합성 페르소나 데모라 로그인 없이 공개한다. 실제 사용자 데이터를 다루게 되면
# auth=django_auth 와 본인 확인(request.user ↔ user_id)을 붙인다.
@router.get(
    "/users/{user_id}/analysis",
    response=UserAnalysis,
    auth=None,
    url_name="user-analysis",
)
def user_analysis(request, user_id: str, filters: Query[AnalysisQuery]):
    """지출 분석(새는 돈 TOP 3)과 저축 목표에 맞는 적금 추천·만기 수령액."""
    try:
        return services.analyze_user(
            user_id,
            months=filters.months,
            goal_amount=filters.goal_amount,
            goal_months=filters.goal_months,
        )
    except LookupError as exc:
        raise HttpError(404, "사용자를 찾을 수 없습니다.") from exc
    except GoogleAPIError as exc:
        raise HttpError(502, "분석 데이터를 불러오지 못했습니다.") from exc
