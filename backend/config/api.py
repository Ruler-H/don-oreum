"""django-ninja API 진입점. 각 앱의 Router 를 여기에 등록한다."""

from django.conf import settings
from ninja import NinjaAPI
from ninja.security import django_auth

from core.api import router as core_router
from savings.api import router as savings_router

api = NinjaAPI(
    title="don-oreum API",
    version="1.0.0",
    # 기본은 로그인(세션) 필요. 공개 엔드포인트는 auth=None 을 명시한다.
    # django_auth 는 세션 인증과 함께 CSRF 검사도 수행한다.
    auth=django_auth,
    # Swagger 문서(/api/docs)는 DEBUG 에서만 노출
    docs_url="/docs" if settings.DEBUG else None,
)

api.add_router("/", core_router)
api.add_router("/", savings_router)
