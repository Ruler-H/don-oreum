---
description: Django(ninja) API 변경을 프론트엔드 타입과 API 클라이언트에 반영
argument-hint: "[앱 이름 또는 엔드포인트]"
---

대상: $ARGUMENTS (비어 있으면 `git diff` 에서 변경된 `*/api.py` / `*/schemas.py` 기준)

1. **API 계약 확인**: backend 의 OpenAPI 스키마를 기준으로 삼는다.
   ```
   cd backend && pdm run python -c "import django, json, os; os.environ.setdefault('DJANGO_SETTINGS_MODULE','config.test_settings'); django.setup(); from config.api import api; print(json.dumps(api.get_openapi_schema(), ensure_ascii=False, indent=2))"
   ```
   대상 엔드포인트의 경로, HTTP 메서드, 인증 여부, 요청·응답 스키마(필드 타입, required, nullable)를 정리한다. 필요하면 `schemas.py` 를 직접 읽어 보완한다.
2. frontend `src/api/` 의 해당 타입과 호출 함수를 찾는다. 없으면 기존 패턴에 맞춰 새로 만든다.
3. 필드 매핑 규칙:
   - Schema 필드명(`snake_case`)은 프론트에서도 그대로 쓴다 (자동 변환 레이어가 생기기 전까지).
   - `Optional[T]` / `T | None` → `T | null`. 기본값이 있어 required 가 아니면 선택 속성 `?`
   - `datetime` / `date` → `string` (ISO 8601), `Decimal` → `string`
   - 인증이 필요한 엔드포인트(`auth=django_auth` 를 지정한 것)는 `credentials: "include"` 와 CSRF 토큰 헤더(`X-CSRFToken`)를 붙인다.
4. 변경 후 `npm run typecheck` 로 영향받는 컴포넌트를 찾아 함께 수정한다.
5. 바뀐 엔드포인트와 필드를 표로 보고한다.
