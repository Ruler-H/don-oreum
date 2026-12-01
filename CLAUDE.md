# don-oreum

React 프론트엔드 + Django 백엔드 모노레포.

## 구조

```
frontend/   React (Vite + TypeScript, npm)   → 세부 규칙: frontend/CLAUDE.md
backend/    Django (+ django-ninja, pdm)     → 세부 규칙: backend/CLAUDE.md
data/       로컬 데이터 (git 미추적, 코드에서 경로 하드코딩 금지)
.claude/    Claude Code 하네스 (settings, hooks, agents, commands)
infra/      배포 인프라 준비 스크립트 (Cloud Build 트리거). 배포 설정은 루트 cloudbuild.yaml
```

## 공통 규칙

- 응답·주석·커밋 메시지는 한국어로 작성한다. 코드 식별자는 영어.
- `backend/` 또는 `frontend/` 관련 작업은 파일 수정뿐 아니라 명령 실행(테스트, 린트, 서버, 마이그레이션 등) 전에도 해당 디렉토리의 CLAUDE.md를 먼저 읽는다. 양쪽에 걸친 작업이면 둘 다 읽는다.
- 비밀값은 `.env`에만 둔다. `.env`는 읽거나 출력하지 않는다(훅으로 차단됨). 필요한 키 목록은 `.env.example`에 기록한다.
- 변경을 마치면 해당 영역의 lint/test를 통과시킨 뒤 완료를 보고한다. 실패하면 실패 사실과 출력을 그대로 보고한다.
- 요청을 처리하는 데 필요한 결정(구현 방식, 파일 구성, 커밋 분리, 필요한 의존성 추가 등)은 묻지 않고 스스로 판단해 진행하고, 끝난 뒤 무엇을 왜 했는지 보고한다. 요청과 무관한 리팩터링은 하지 않고 제안만 한다.
- API 계약(엔드포인트, 요청/응답 스키마)을 바꾸면 frontend와 backend를 같은 작업에서 함께 맞춘다.

## Git

- 기본 브랜치 `main`에서 바로 커밋하고 push한다. 작업 브랜치(`feat/…`, `fix/…`)는 사용자가 요청할 때만 만든다.
- 커밋은 사용자가 요청할 때만 한다(`/commit` 사용 권장). force push, rebase, reset --hard는 하지 않는다.

### 커밋 메시지

```
<gitmoji> <type>(<scope>): <제목>

<본문: 무엇을 왜 바꿨는지, 선택>

<꼬리말: Closes #12, BREAKING CHANGE: …, 선택>
```

| gitmoji | type | 용도 |
|---|---|---|
| ✨ | feat | 새 기능 |
| 🐛 | fix | 버그 수정 |
| 🚑️ | hotfix | 긴급 수정 |
| ♻️ | refactor | 동작 변화 없는 구조 개선 |
| ⚡️ | perf | 성능 개선 |
| 🎨 | style | 포맷·코드 스타일 |
| ✅ | test | 테스트 추가·수정 |
| 📝 | docs | 문서 |
| 🗃️ | db | 모델·마이그레이션 |
| 📦️ | build | 의존성·빌드 설정 |
| 👷 | ci | CI 설정 |
| 🔧 | chore | 기타 설정·잡무 |
| 🔥 | remove | 코드·파일 삭제 |
| ⏪️ | revert | 되돌리기 |

- scope(선택): `frontend` `backend` `data` `claude` `infra` 중 하나. 양쪽 모두 바뀌면 생략한다.
- 제목은 한국어 명사형으로 끝내고("…추가", "…수정"), 마침표를 붙이지 않는다. 제목 줄은 최대 72자다.
- 하위 호환이 깨지는 변경은 type 뒤에 `!`를 붙인다(`✨ feat(backend)!: …`).
- 한 커밋에는 한 가지 성격의 변경만 담는다.
- Co-Authored-By 같은 AI 트레일러는 넣지 않는다.
- 형식은 `.githooks/commit-msg`가 검사한다. 클론한 뒤 `git config core.hooksPath .githooks`를 한 번 실행한다.

## 자주 쓰는 명령

| 작업 | 명령 |
|---|---|
| 프론트 개발 서버 | `cd frontend && npm run dev` |
| 프론트 검사 | `cd frontend && npm run lint && npm run typecheck && npm test` |
| 백엔드 개발 서버 | `cd backend && pdm run dev` (ASGI: `pdm run asgi`) |
| 백엔드 검사 | `cd backend && pdm run check` |

## 슬래시 커맨드

- `/commit` — 변경 분석 후 규칙에 맞는 커밋 생성
- `/push [pr]` — 현재 브랜치(main 포함) push, 작업 브랜치에서 `pr` 인자를 주면 PR까지 생성
- `/check` — 변경 영역의 lint·타입·테스트 일괄 실행
- `/api-sync` — Django API 변경을 프론트 타입/클라이언트에 반영
- `/migrate` — Django 마이그레이션 생성 및 검토
