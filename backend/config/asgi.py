"""
ASGI 진입점 (uvicorn config.asgi:application).

- /mcp     → 돈오름 MCP 서버 (Streamable HTTP, agents.mcp_server)
- 그 밖    → Django

MCP 앱은 시작 시 세션 매니저를 띄워야 하므로 lifespan 이벤트는 MCP 앱으로 보낸다
(Django ASGI 는 lifespan 을 쓰지 않는다). runserver(WSGI)에서는 /mcp 가 열리지 않는다.
"""

import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

django_app = get_asgi_application()  # Django 설정을 먼저 올린 뒤 MCP 앱을 불러온다

from agents.mcp_server import http_app  # noqa: E402

mcp_app = http_app()


async def application(scope, receive, send):
    if scope["type"] == "lifespan" or scope.get("path", "").startswith("/mcp"):
        await mcp_app(scope, receive, send)
    else:
        await django_app(scope, receive, send)
