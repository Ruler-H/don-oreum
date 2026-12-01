from google.api_core.exceptions import GoogleAPIError
from ninja import Field, Query, Router, Schema
from ninja.errors import HttpError
from ninja.errors import ValidationError as NinjaValidationError
from pydantic import ValidationError

from agents import quick, resilience, services, streaming
from agents.mcp_client import ToolCallError, ToolNotFound
from agents.orchestrator import UserPlan
from agents.quick import QuickPlan, QuickPlanRequest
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


class PlanStreamQuery(AnalysisQuery):
    demo: bool = Field(False, description="데모 모드: 저장한 결과를 진행 과정과 함께 재생")


class PlanRequest(AnalysisQuery):
    """실행 계획 요청 본문 (생략하면 기본값과 사용자 저축 목표)."""


# 합성 페르소나 데모라 로그인 없이 공개 (user_analysis 와 같은 이유)
@router.post(
    "/users/{user_id}/plan",
    response=UserPlan,
    auth=None,
    url_name="user-plan",
    # 본문은 선택이다 (비우면 기본값). ninja 는 빈 본문을 파싱 오류로 보므로 직접 읽는다
    openapi_extra={
        "requestBody": {
            "required": False,
            "content": {"application/json": {"schema": PlanRequest.model_json_schema()}},
        }
    },
)
async def user_plan(request, user_id: str):
    """이번 달 실행 계획 (MCP 도구로 데이터 수집 → 지출 분석·상품 비교 병렬 → 플래너)."""
    payload = _plan_request(request)
    try:
        return await resilience.serve_plan(
            user_id,
            months=payload.months,
            goal_amount=payload.goal_amount,
            goal_months=payload.goal_months,
        )
    except ToolNotFound as exc:
        raise HttpError(404, "사용자를 찾을 수 없습니다.") from exc
    except (ToolCallError, GoogleAPIError) as exc:
        raise HttpError(502, "실행 계획을 만들지 못했습니다.") from exc
    except TimeoutError as exc:
        raise HttpError(504, "실행 계획을 만드는 데 시간이 너무 오래 걸렸습니다.") from exc


# 합성 페르소나 데모라 로그인 없이 공개 (user_analysis 와 같은 이유)
@router.get(
    "/users/{user_id}/plan/snapshot",
    response=UserPlan,
    auth=None,
    url_name="user-plan-snapshot",
)
def user_plan_snapshot(request, user_id: str):
    """시연용 스냅샷 (미리 저장한 정상 결과).

    화면이 미리 받아 두고, 서버에 닿지 못할 때 보여 준다.
    """
    if snapshot := resilience.load_snapshot(user_id):
        return snapshot
    raise HttpError(404, "저장된 결과가 없습니다.")


# 합성 페르소나 데모라 로그인 없이 공개 (user_analysis 와 같은 이유)
@router.get(
    "/users/{user_id}/plan/stream",
    auth=None,
    url_name="user-plan-stream",
    openapi_extra={
        "responses": {
            200: {
                "description": (
                    "SSE. `step`(ProgressEvent: 에이전트 시작·끝) 이벤트가 이어지고, "
                    "마지막에 `result`(UserPlan) 또는 `error`({status, message})."
                ),
                "content": {"text/event-stream": {"schema": {"type": "string"}}},
            }
        }
    },
)
def user_plan_stream(request, user_id: str, filters: Query[PlanStreamQuery]):
    """이번 달 실행 계획을 만들며 에이전트 진행 상황을 SSE 로 보낸다 (결과는 POST /plan 과 같다).

    demo=true 면 시연용 저장 결과를 같은 진행 과정으로 다시 재생한다 (Gemini·BigQuery 호출 없음).
    """
    options = {
        "months": filters.months,
        "goal_amount": filters.goal_amount,
        "goal_months": filters.goal_months,
    }
    return streaming.response(request, streaming.plan_maker(user_id, demo=filters.demo, **options))


# ---------------------------------------------------------------------------
# 직접 입력 모드 (거래 내역 없이 혜택 탐색 + 적금 추천)
# ---------------------------------------------------------------------------

SSE_RESPONSE = {
    200: {
        "description": (
            "SSE. `step`·`tool` 이벤트가 이어지고, 마지막에 `result`(QuickPlan) 또는 "
            "`error`({status, message})."
        ),
        "content": {"text/event-stream": {"schema": {"type": "string"}}},
    }
}


@router.post("/quick-plan", response=QuickPlan, auth=None, url_name="quick-plan")
async def quick_plan(request, payload: QuickPlanRequest):
    """나이·지역·월 소득·저축 목표만으로 혜택 탐색과 적금 추천 (두 에이전트 병렬, MCP 도구)."""
    try:
        return await quick.run_quick(payload)
    except (ToolCallError, GoogleAPIError) as exc:
        raise HttpError(502, "추천을 만들지 못했습니다.") from exc


@router.get(
    "/quick-plan/stream",
    auth=None,
    url_name="quick-plan-stream",
    openapi_extra={"responses": SSE_RESPONSE},
)
def quick_plan_stream(request, payload: Query[QuickPlanRequest]):
    """직접 입력 모드를 만들며 에이전트 진행 상황을 SSE 로 보낸다.

    결과는 POST /quick-plan 과 같다.
    """

    def make(on_event, on_tool, on_partial):  # 직접 입력은 10초 안팎이라 중간 결과를 보내지 않는다
        return quick.run_quick(payload, on_event=on_event, on_tool=on_tool)

    return streaming.response(request, make)


def _plan_request(request) -> PlanRequest:
    """JSON 본문이 있으면 검증하고, 없으면 기본값. 검증 실패는 422."""
    is_json = request.content_type == "application/json"
    raw = request.body if is_json and request.body.strip() else b"{}"
    try:
        return PlanRequest.model_validate_json(raw)
    except ValidationError as exc:
        errors = exc.errors(include_url=False, include_context=False, include_input=False)
        raise NinjaValidationError(errors) from exc
