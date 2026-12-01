from django.conf import settings
from django.http import FileResponse, HttpResponse
from django.views.decorators.cache import never_cache


@never_cache  # 배포마다 바뀌는 해시 파일명을 바로 가리키도록 index.html 은 캐시하지 않는다
def spa(request, path: str = ""):
    """React 앱의 index.html. /api·/mcp·/admin·/static 밖의 모든 경로에서 같은 화면을 준다."""
    index = settings.FRONTEND_DIST / "index.html"
    if not index.is_file():
        return HttpResponse(
            "프론트엔드 빌드가 없습니다. "
            "개발 중이면 frontend 에서 npm run dev (http://localhost:5173) 를 쓰세요.",
            status=404,
            content_type="text/plain; charset=utf-8",
        )
    return FileResponse(index.open("rb"), content_type="text/html; charset=utf-8")
