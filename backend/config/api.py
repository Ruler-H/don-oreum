"""django-ninja API 진입점. 각 앱의 Router 를 여기에 등록한다."""

from django.conf import settings
from ninja import NinjaAPI

from agents.api import router as agents_router
from core.api import router as core_router
from savings.api import router as savings_router

api = NinjaAPI(
    title="don-oreum API",
    version="1.0.0",
    # 기본은 공개. 로그인이 필요한 엔드포인트에만 auth=django_auth 를 지정한다.
    # (from ninja.security import django_auth: 세션 인증 + CSRF 검사)
    auth=None,
    # Swagger 문서(/api/docs)는 DEBUG 에서만 노출
    docs_url="/docs" if settings.DEBUG else None,
)

api.add_router("/", core_router)
api.add_router("/", savings_router)
api.add_router("/", agents_router)
