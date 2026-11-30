from google.api_core.exceptions import GoogleAPIError
from ninja import Query, Router
from ninja.errors import HttpError

from savings import services
from savings.schemas import SavingOut, SavingsQuery

router = Router(tags=["savings"])


@router.get("/savings", response=list[SavingOut], url_name="savings-list")
def list_savings(request, filters: Query[SavingsQuery]):
    """저축 기간별 적금 상품을 최고 우대 금리 순으로 조회한다."""
    try:
        return services.list_savings_by_term(filters.months)
    except GoogleAPIError as exc:
        raise HttpError(502, "적금 상품 데이터를 불러오지 못했습니다.") from exc
