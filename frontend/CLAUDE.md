# frontend (React)

## 스택
- React + TypeScript, Vite, npm (Node 24 LTS)
- 린트/포맷: ESLint(flat config) + Prettier (편집 시 훅이 자동 실행. `node_modules` 가 없으면 건너뛴다)
- 테스트: Vitest + React Testing Library (jsdom)

## 배포 구조
- **Cloud Run 서비스 하나**에서 Django 가 React 빌드 결과를 같이 서빙한다 (11/30 결정). 프론트 전용 서버·CORS 없음.
- 빌드 결과는 Docker 이미지 빌드 단계에서 만들어 Django 에 넣는다. 프론트를 바꿔도 `main` push 로 같이 배포된다.
- Django 가 쓰는 경로: `/api/`, `/mcp`, `/admin/`, `/static/`. 프론트 라우트는 이 경로를 쓰지 않는다. 그 밖의 경로는 Django 가 `index.html` 을 돌려준다(SPA).

## API
- 백엔드 호출은 `src/api/` 에 모은다. 컴포넌트에서 `fetch` 를 직접 호출하지 않는다.
- 기본 URL 은 `import.meta.env.VITE_API_BASE_URL ?? ""`. 운영·개발 모두 비워 두고 같은 출처의 `/api/...` 로 부른다.
  개발 서버는 Vite proxy(`/api`, `/mcp` → `http://localhost:8000`)로 Django 에 붙는다. URL 하드코딩 금지.
- 응답 타입은 백엔드 OpenAPI(`/api/openapi.json`, Pydantic 계약)와 일치시킨다. 백엔드 스키마가 바뀌면 `/api-sync`.
- 주요 엔드포인트 (합성 페르소나 `u001`~`u003`, 로그인 없음)
  | 메서드 | 경로 | 내용 | 응답 시간 |
  |---|---|---|---|
  | POST | `/api/users/{id}/plan` | 이번 달 실행 계획 (지출 분석·혜택·적금·계획 전체) | 10~20초 (캐시 시 0.2초) |
  | GET | `/api/users/{id}/analysis` | 지출 분석 + 적금 추천 | 5~14초 |
  | GET | `/api/savings?months=12` | 적금 목록 | 1~2초 |
- 계획 API 는 느리다. 로딩 상태(단계 안내)를 반드시 보여 주고, 요청 중 중복 클릭을 막고, 60초 타임아웃과 오류 화면(404·422·502)을 둔다.

## 화면 규칙
- **숫자는 백엔드 계산값만 쓴다.** 이자·만기액·절감액·합계를 프론트에서 다시 계산하지 않는다 (LLM 숫자 오류를 막으려고 계산을 백엔드에 모았다).
- 금액 표기는 백엔드(`agents/narration.py` `won`)와 같게: `335000` → `33만 5,000원`, `2300000` → `230만 원`. `src/lib/format.ts` 한곳에 두고 테스트한다.
- 설명 문장(`summary`, `reason`, `tip`, `detail`, `recommendation_reason`)은 그대로 보여 준다. 프론트에서 고치거나 요약하지 않는다.
- `ai_explained=false` 여도 정상 화면이다 (Gemini 대신 템플릿 문장).
- 혜택 자격은 세 가지로 구분해 보여 준다: 받을 수 있음 / 확인 필요(`unmet_conditions` 함께) / 해당 없음.
- 금리·혜택 화면에는 고지 문구를 붙인다: 공시 기준 금리는 가입 시점에 달라질 수 있음, 우대 금리는 조건 충족 시에만, 혜택 자격은 기관 확인 필요. 투자 권유·수익 보장 표현 금지.
- 한국어 UI, 모바일 우선 (부스 시연).

## 규칙
- 함수형 컴포넌트와 훅만 사용한다. `any` 금지, 불가피하면 `unknown` 후 좁힌다.
- 컴포넌트 파일은 PascalCase(`UserCard.tsx`), 훅은 `useXxx.ts`.
- 새 컴포넌트·훅에는 테스트를 함께 작성한다 (`*.test.tsx`). 네트워크는 `src/api/` 모듈을 mock 한다.

## 명령
`frontend/` 에서 실행한다.
```
npm run dev        # 개발 서버 (http://localhost:5173, /api 는 Django 로 proxy → 백엔드 pdm run dev 같이 실행)
npm run build      # 프로덕션 빌드
npm run preview    # 빌드 결과 확인
npm run lint       # ESLint
npm run format     # Prettier 일괄 적용
npm run typecheck  # tsc --noEmit
npm test           # Vitest 한 번 실행 (watch 아님. watch 는 npm run test:watch)
```
