from django.contrib import admin
from django.urls import path, re_path

from core.views import spa

from .api import api

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", api.urls),
    # 그 밖의 경로는 React 앱 (/mcp 는 config.asgi 에서, /static 은 whitenoise 가 먼저 처리한다)
    re_path(r"^(?!api/|admin/|static/|mcp).*$", spa, name="spa"),
]
