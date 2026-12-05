# frontend (React)

## 스택

- React 19 + TypeScript 7, Vite 8, npm (Node 24 LTS, `.nvmrc`)
- 린트/포맷: oxlint(`.oxlintrc.json`) + Prettier(`.prettierrc.json`) (편집 시 훅이 자동 실행. `node_modules` 가 없으면 건너뛴다)
- 테스트: Vitest + React Testing Library (jsdom)

## 배포 구조

- **Cloud Run 서비스 하나**에서 Django 가 React 빌드 결과를 같이 서빙한다 (11/30 결정). 프론트 전용 서버·CORS 없음.
- 빌드 결과는 루트 `Dockerfile` 1단계에서 만들어 Django 에 넣는다(`/static/` 기준 경로). 프론트를 바꿔도 `main` push 로 같이 배포된다.
- 화면 상태는 URL 쿼리로 연다: `/?user=u002`, 직접 입력은 `/?mode=quick` (시연·스크린샷용).
- Django 가 쓰는 경로: `/api/`, `/mcp`, `/admin/`, `/static/`. 프론트 라우트는 이 경로를 쓰지 않는다. 그 밖의 경로는 Django 가 `index.html` 을 돌려준다(SPA).

## API

- 백엔드 호출은 `src/api/` 에 모은다. 컴포넌트에서 `fetch` 를 직접 호출하지 않는다.
- 기본 URL 은 `import.meta.env.VITE_API_BASE_URL ?? ""`. 운영·개발 모두 비워 두고 같은 출처의 `/api/...` 로 부른다.
  개발 서버는 Vite proxy(`/api`, `/mcp` → `http://localhost:8000`)로 Django 에 붙는다. URL 하드코딩 금지.
- 응답 타입은 백엔드 Pydantic 계약에서 생성한다: `npm run api:types` → `src/api/schema.d.ts` (직접 고치지 않는다).
  컴포넌트는 `src/api/types.ts` 의 별칭을 쓴다. 백엔드 스키마가 바뀌면 이 명령을 다시 돌린다(`/api-sync`).
- 주요 엔드포인트 (합성 페르소나 `u001`~`u003`, 로그인 없음)
  | 메서드 | 경로                                                                            | 내용                                                     | 응답 시간                     |
  | ------ | ------------------------------------------------------------------------------- | -------------------------------------------------------- | ----------------------------- |
  | GET    | `/api/users/{id}/plan/stream`                                                   | 실행 계획 + 에이전트 진행 상황 (SSE, 화면은 이것을 쓴다) | 20~30초 (캐시 시 바로 result) |
  | GET    | `/api/users/{id}/plan/snapshot`                                                 | 시연용 스냅샷 (페이지를 열 때 미리 받아 둠)              | 즉시                          |
  | POST   | `/api/quick-plan/stream`                                                        | 직접 입력 모드 (JSON 본문, SSE). 거래 내역·항목별 지출을 넣으면 사람 결과와 같은 지출 분석·계획까지 | 10~25초                       |
  | POST   | `/api/statements`                                                               | 거래 내역 파일(.xls·.xlsx·CSV, 3개까지)을 읽어 분류 (저장 안 함). 결과 `transactions` 를 위 본문에 | 1~3초                         |
  | POST   | `/api/what-if`                                                                  | '만약에' 시뮬레이터: 계획의 `plan.what_if`(계산 재료) + 슬라이더 값 → 목표까지 개월 (LLM·BigQuery 없음) | 즉시 (0.15초 디바운스) |
  | POST   | `/api/guardrail/check-text`                                                     | 가드레일 체험: 넣은 문장(300자까지)을 문장 규칙(오인 표현·투자상품·개인정보)으로 검사 (LLM 없음) | 즉시 |
  | POST   | `/api/users/{id}/plan`                                                          | 이번 달 실행 계획 (진행 상황 없이 결과만)                | 20~30초 (캐시 시 0.2초)       |
  | GET    | `/api/users/{id}/analysis`                                                      | 지출 분석 + 적금 추천                                    | 5~14초                        |
  | GET    | `/api/savings?months=12`                                                        | 적금 목록                                                | 1~2초                         |
- 계획 스트림 이벤트: `step`(ProgressEvent: 에이전트 `start`/`done`/`fallback`/`error`)·`tool`(ToolEvent: 에이전트가 부른 MCP 도구)·`partial`(PartialResult: 먼저 끝난 지출·혜택·적금 결과) 여러 개 → 마지막에 `result`(UserPlan) 또는 `error`({status, message}).
  `src/api/plan.ts` `streamPlan` 이 읽는다 (EventSource 대신 fetch: 취소·상태 코드 처리). ProgressEvent·ToolEvent·PartialResult 타입은 OpenAPI 에 없어 `src/api/types.ts` 에서 직접 맞춘다.
- 계획 API 는 느리다. 로딩 상태(에이전트 진행 상황)를 반드시 보여 주고, 요청 중 중복 클릭을 막고, 타임아웃(스트림 120초, 그 밖 60초)과 오류 화면(404·422·502)을 둔다.

## 화면 규칙

- **숫자는 백엔드 계산값만 쓴다.** 이자·만기액·절감액·합계를 프론트에서 다시 계산하지 않는다 (LLM 숫자 오류를 막으려고 계산을 백엔드에 모았다). '만약에' 슬라이더도 화면에서 계산하지 않고 `/api/what-if` 로 다시 계산한다. 예외: 입력 중 미리 보기(직접 입력의 항목별 지출 합계·남는 돈처럼 사용자가 넣은 값을 더한 것)는 화면에서 계산한다. 제출 뒤 결과는 백엔드 값만 쓴다.
- 금액 표기는 백엔드(`agents/narration.py` `won`)와 같게: `335000` → `33만 5,000원`, `2300000` → `230만 원`. `src/lib/format.ts` 한곳에 두고 테스트한다.
- 설명 문장(`summary`, `reason`, `tip`, `detail`, `recommendation_reason`)은 그대로 보여 준다. 프론트에서 고치거나 요약하지 않는다.
- `ai_explained=false` 여도 정상 화면이다 (Gemini 대신 템플릿 문장).
- `source="snapshot"`(서버가 실패·지연으로 대신 보낸 결과, 또는 서버에 닿지 못해 미리 받아 둔 결과)이면 안내 문구를 보이고 처리 시간 요약은 숨긴다. `degraded` 에 에이전트가 있으면 그 단계를 기본 결과로 대신했다고 알린다 (`PlanNotice`).
- 혜택 자격은 세 가지로 구분해 보여 준다: 받을 수 있음 / 확인 필요(`unmet_conditions` 함께) / 해당 없음.
- 금리·혜택 화면에는 고지 문구를 붙인다: 공시 기준 금리는 가입 시점에 달라질 수 있음, 우대 금리는 조건 충족 시에만, 혜택 자격은 기관 확인 필요. 투자 권유·수익 보장 표현 금지.
- 한국어 UI, 모바일 우선 (부스 시연).

## 디자인 원칙 (AI 가 만든 티가 나지 않게)

기준은 "제주에서 만든 차분한 금융 앱"이다. 화려함보다 정보가 또렷한 쪽을 택한다.

- **토큰만 쓴다.** `src/styles/tokens.css` 는 팔레트(`--palette-*`, 이 파일 안에서만)와 역할 토큰 두 층이다. 컴포넌트 CSS 는 역할 토큰(`--color-*`, `--status-*`, `--font-*`, `--space-*`, `--radius-*`, `--shadow-*`)만 쓰고, hex·rgb·임의 글자 크기를 쓰지 않는다. 새 값이 필요하면 토큰을 추가한다. `src/styles/tokens.test.ts` 가 검사한다.
- **색 역할 (제주 4색).**
  | 역할 | 토큰 | 쓰는 곳 |
  |---|---|---|
  | 오름 초록 | `--color-primary`(막대·표시) `-strong`(글자·주 버튼) `-soft`(선택 바탕) | 메인 색, 달성과 진행 |
  | 귤 주황 | `--color-money`(글자) `-accent`(선) `-soft` | 돈 숫자 강조 (만기 금액, 아끼는 돈, 더 받는 돈) |
  | 바다 파랑 | `--color-info` `-soft` | 정보·안내, 링크, MCP 도구 |
  | 현무암 회색 | `--color-text` `-secondary` `-muted`, `--color-disabled` | 본문, 보조 텍스트, 비활성 |
  상태: 충족 `--status-met`(초록) / 확인 필요·옮기면 충족 `--status-check`(파랑) / 해당 없음 `--status-unmet`(회색). 붉은 흙(`--color-danger`)은 오류 화면에만 쓰고 상태·경고 문구에는 쓰지 않는다. 배경은 억새(`--color-background`).
- **서체: Pretendard 하나, 글자 4단계.** `--font-size-display`(큰 숫자) / `-title`(제목) / `-body`(본문) / `-caption`(라벨·근거·고지). 굵기는 `--font-weight-regular/strong/bold`. 모든 숫자는 `tabular-nums` (base.css 가 전체에 적용).
- **모서리·그림자:** `--radius-sm`(배지·막대·입력) / `--radius-md`(칩·안내 상자·아이콘 바탕) / `--radius-lg`(12px, 맨 위에 놓인 카드) / `--radius-pill`(단계 탭). 그림자는 아주 옅은 두 단계뿐: `--shadow-card`(사람 카드·적금 카드처럼 맨 위에 놓인 카드, 테두리는 `--color-border-card`로 옅게)와 `--shadow-raised`(맨 위 요약). 카드 안의 카드·표의 줄·칩에는 그림자를 쓰지 않는다 (12/3 결정: 납작한 테두리 상자 대신 종이 같은 깊이).
- **레이아웃:** 모바일 폭(360~430px) 기준 한 줄 흐름. 정보 위계에 따라 구획의 모양을 다르게 한다 (목록은 목록, 표는 표, 핵심 숫자 하나만 크게).
  큰 화면(64rem 이상, 부스 모니터·TV)은 2단: 결과는 왼쪽 요약·단계·진행 상황(따라오는 칸, `--aside-width`) + 오른쪽 상세, 첫 화면은 왼쪽 서비스 소개 + 오른쪽 사람 고르기. 120rem(1920px) 이상은 기준 글자를 125% 로 (부스 TV 가독성. 1800px 같은 가까이서 보는 화면은 그대로). 1920px 와 390px 를 함께 확인한다.
- **접근성:** 상태를 색만으로 구분하지 않는다 (아이콘·글자를 함께). 글자·배경 대비 4.5:1 이상 (`tokens.test.ts` 가 주요 조합을 검사).
- **문구:** 짧은 존댓말. 느낌표·과장·번역투 금지 ("여정", "잠재력", "스마트한", "~해보세요!" 남발 X). 백엔드 설명 문장의 톤과 맞춘다.

금지 (흔한 AI 생성 UI 패턴)

- 보라·파랑·핑크 그라데이션, 글래스모피즘(반투명 블러), 네온 글로우, 무지개 강조
- 제목·버튼·목록 앞 이모지, ✨·🚀 같은 장식 아이콘, 의미 없는 아이콘 나열
- 모든 정보를 같은 크기의 둥근 카드 + 그림자 격자로 나열하기, 카드 안의 카드
- 큰 숫자만 띄운 통계 카드 남발, 중앙 정렬 히어로 + 큰 CTA 버튼
- 과한 둥근 모서리(`rounded-3xl` 급), 두꺼운 그림자, 호버 때 튀어오르는 애니메이션
- Inter·시스템 영문 서체를 한글 UI 에 그대로 쓰기, 의미 없는 회색 플레이스홀더 텍스트

참고 화면은 `docs/design/references/` 에 둔다. 화면을 크게 바꾼 뒤에는 `design-reviewer` 에이전트로 모바일 스크린샷을 점검한다.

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
npm run lint       # oxlint
npm run format     # Prettier 일괄 적용
npm run typecheck  # tsc --noEmit
npm test           # Vitest 한 번 실행 (watch 아님. watch 는 npm run test:watch)
npm run api:types  # 백엔드 계약 → src/api/schema.d.ts (backend pdm 환경 필요)
```
