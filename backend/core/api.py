from ninja import Router, Schema

router = Router(tags=["core"])


class HealthOut(Schema):
    status: str


@router.get("/health", response=HealthOut, auth=None, url_name="health")
def health(request):
    """프론트엔드 연결 확인용 (로그인 불필요)."""
    return {"status": "ok"}
