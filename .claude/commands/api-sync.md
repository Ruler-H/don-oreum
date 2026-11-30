---
description: Django API(serializer/url) 변경을 프론트엔드 타입과 API 클라이언트에 반영
argument-hint: "[앱 이름 또는 엔드포인트]"
---

대상: $ARGUMENTS (비어 있으면 `git diff` 에서 변경된 serializers.py / views.py / urls.py 기준)

1. backend 에서 대상 엔드포인트의 URL, HTTP 메서드, 요청/응답 필드(serializer 필드 타입, required, read_only, nullable)를 정리한다.
2. frontend `src/api/` 의 해당 타입과 호출 함수를 찾는다. 없으면 기존 패턴에 맞춰 새로 만든다.
3. 필드 매핑 규칙:
   - Django `snake_case` 필드는 프론트에서도 그대로 쓴다 (자동 변환 레이어가 생기기 전까지).
   - `null=True` → `T | null`, `required=False` → 선택 속성 `?`
   - DateTimeField → `string` (ISO 8601)
4. 변경 후 `npm run typecheck` 로 영향받는 컴포넌트를 찾아 함께 수정한다.
5. 바뀐 엔드포인트와 필드를 표로 보고한다.
