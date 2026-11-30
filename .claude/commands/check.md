---
description: 변경된 영역(frontend/backend)의 lint·타입·테스트를 실행하고 결과를 요약
allowed-tools: Bash, Read
---

`git status --porcelain` 과 `git diff --name-only HEAD` 로 변경된 파일을 확인하고, 변경이 있는 영역만 검사한다. $ARGUMENTS 로 `frontend` 또는 `backend` 가 주어지면 그 영역만 검사한다.

**backend 변경 시** (`backend/` 에서):
1. `pdm run ruff check .`
2. `pdm run ruff format --check .`
3. `pdm run python manage.py check --settings=config.test_settings`
4. `pdm run python manage.py makemigrations --check --dry-run --settings=config.test_settings` (누락된 마이그레이션 확인)
5. `pdm run pytest -q`

**frontend 변경 시** (`frontend/` 에서):
1. `npm run lint`
2. `npm run typecheck`
3. `npm test -- --run`

도구가 아직 설치되지 않은 단계는 건너뛰고 "미설치로 건너뜀"이라고 표시한다.

결과는 단계별 ✅/❌ 표로 요약하고, 실패한 단계는 핵심 오류 출력을 함께 보여준다. 수정은 하지 말고 수정 방향만 제안한다.
