# 돈오름 에이전트 아키텍처

제주 청년의 거래 내역에서 새는 돈을 찾고, 놓치고 있던 청년 혜택과 맞는 적금을 골라 목표까지의 저축 계획을 짜 준다.
5개 에이전트가 Pydantic 계약으로 데이터를 주고받고, 가드레일을 통과한 계획만 사용자에게 나간다.

![돈오름 에이전트 아키텍처 (개념도)](architecture-flow.png)

- 위 그림은 에이전트 역할을 보여 주는 개념도(슬라이드용)다. 실제 실행 순서는 아래 흐름처럼 세 에이전트가 동시에 돌고, 도구는 MCP 로 부른다.
- 흐름도 원본: [`architecture-flow.svg`](architecture-flow.svg) (1600×900, PNG는 슬라이드용 2배 해상도)
- 계약 코드: [`backend/agents/schemas.py`](../backend/agents/schemas.py), 도구 함수: [`backend/agents/tools.py`](../backend/agents/tools.py), 테스트: `backend/agents/tests/`

## 흐름

```mermaid
flowchart LR
    REQ["페르소나 선택<br/>GET /api/users/{id}/plan/stream"] --> D["데이터 조회<br/>MCP 도구 5개 병렬"]
    D --> S["1 지출 분석<br/>SpendingAnalysis"]
    D --> B["2 혜택 탐색<br/>BenefitSearchResult"]
    D --> P["3 상품 비교<br/>ProductComparison"]
    S --> PL["4 플래너<br/>SavingsPlan"]
    B --> PL
    P --> PL
    PL --> G{"5 가드레일<br/>GuardrailResult"}
    G -- pass --> RES["UserPlan"]
    G -- "revise (최대 1회)" --> PL
    G -- block --> SAFE["시연용 스냅샷 / 안전 안내"]
```

1. 오케스트레이터(`agents/orchestrator.py` `run_plan`)가 MCP 도구 5개로 프로필·목표·지출·새는 돈·탐나는전 절약액을 동시에 가져온다.
2. **지출 분석**·**혜택 탐색**·**상품 비교**를 동시에 돌린다. 상품 비교는 지출 분석의 설명 문장을 기다리지 않고 숫자(`spending.numbers_only`)만 받아 바로 시작한다.
3. **플래너**가 세 결과를 합쳐 계획을 만든다.
4. **가드레일** 판정
   - `pass`: 응답으로 내보낸다.
   - `revise`: 지적 사항(`revision_feedback`)을 붙여 플래너를 한 번 더 돌린다(지출·추천 문장 문제는 템플릿 문장으로 교체). 다시 검사해 오류가 남으면 `block`.
   - `block`: 기본 요청이면 시연용 스냅샷(`resilience.serve_plan`), 아니면 화면에서 안전 안내.

### 구현: MCP 도구 + 병렬 실행 (`POST /api/users/{user_id}/plan`)

`agents/orchestrator.py` `run_plan` — 도구는 MCP 서버(`agents/mcp_server.py`)로 노출하고, 오케스트레이터는 MCP 클라이언트(`agents/mcp_client.py`)로 부른다.

| 단계 | 병렬로 도는 일 |
|---|---|
| 1 데이터 | MCP `get_user_profile` ∥ `get_savings_goal` ∥ `get_monthly_spending` ∥ `find_leaks` ∥ `estimate_local_currency` (탐나는전) |
| 2 분석 | 지출 분석 설명(Gemini) ∥ 혜택 탐색(MCP `search_policies` ×3 → 자격 판정 Gemini) ∥ 상품 비교(MCP `search_savings` → `get_saving_conditions` → 규칙 판정 → 추천 이유 Gemini) |
| 3 계획 | 플래너 (`agents/planner.py`) |

- 상품 비교·플래너는 숫자만 쓰므로 지출 분석의 설명 문장을 기다리지 않는다(`spending.numbers_only`로 바로 시작).
- 응답의 `steps`에 단계별 시작 시각·소요 시간, `tool_calls`에 호출한 MCP 도구가 남는다.
- MCP 서버 도구 10개: `get_user_profile`, `get_savings_goal`, `get_monthly_spending`, `find_leaks`, `estimate_local_currency`, `search_savings`, `get_saving_conditions`, `search_policies`, `get_policies`(핵심 사업을 ID 로), `calculate_savings` (모두 읽기 전용, 결과는 Pydantic 계약).
- 같은 서버를 외부 AI 도구에도 연다: 배포 서버 `/mcp` (Streamable HTTP, stateless, Host 검사) 또는 `pdm run mcp` (stdio). `MCP_SERVER_URL`을 주면 오케스트레이터가 원격 MCP 서버를 쓴다.
- 루트 `.mcp.json` 으로 Claude Code 가 같은 도구를 stdio 로 쓴다 (프로젝트를 열면 `don-oreum` 서버 사용 여부를 묻는다).
- 점검: `manage.py mcp_smoke [--url http://…/mcp]` — MCP 클라이언트로 붙어 도구 10개 목록, `calculate_savings`·`get_user_profile` 호출을 확인한다 (12/1: 인메모리·HTTP·stdio 모두 통과).
- 화면에서 보이게: 에이전트가 도구를 부를 때마다 SSE `tool` 이벤트(`agent`, `tool`, `status`, `seconds`)를 보내고, 진행 목록의 각 에이전트 아래에 부른 도구 이름이 나타난다. 결과 요약에 "MCP 도구를 N번 부르며"가 붙는다.

오케스트레이터는 LLM 라우터가 아니라 순서가 정해진 파이프라인이다. 단계가 고정돼 있어 테스트·비용·지연을 예측할 수 있고, 데모에서 같은 입력이면 같은 경로를 탄다.
응답 시간은 `max(지출 분석 + 상품 비교, 혜택 탐색) + 플래너 + 가드레일`이다.

**병렬 효과 (12/1 실측, `manage.py bench_plan --runs 2`, 페르소나 3명 × 2회, 캐시 없이 실제 BigQuery·Gemini, 중앙값)**

| 구간 | 순서대로 | 병렬 | 단축 |
|---|---|---|---|
| 2단계 (지출 분석·혜택 탐색·상품 비교) | 17.3초 | 9.9초 | 43% |
| 전체 (데이터 → 가드레일) | 31.6초 | 22.3초 | 29% |

Gemini 응답이 가끔 수십 초 늦어(측정 중 병렬 1회가 73초) 평균 대신 중앙값을 쓴다. 시연 전에 다시 재면 숫자가 달라질 수 있다.

**진행 상황 스트리밍 (SSE)** — `GET /api/users/{id}/plan/stream`. 각 단계가 시작·끝날 때 `step` 이벤트(`agent`, `status`, `at`, `seconds`)를 보내고 마지막에 `result`(UserPlan)를 보낸다. 화면은 이것으로 에이전트별 "일하는 중 / ✓ n초"와 오름 단계(지출 점검 ← 데이터·지출 분석, 혜택 찾기 ← 혜택 탐색, 적금 시작 ← 상품 비교, 이번 달 계획 ← 플래너·가드레일)를 채운다. 운영(uvicorn, ASGI)은 async 제너레이터, 개발 서버(runserver, WSGI)는 스레드 + 동기 제너레이터로 흘려보낸다 (`agents/streaming.py`).

## 설계 원칙

| 원칙 | 내용 |
|---|---|
| 숫자는 코드가 계산 | 합계·이자·목표 시뮬레이션은 SQL과 Python 계산기가 한다. Gemini는 분류·조건 해석·문장 작성만 맡는다. |
| 문장 속 숫자도 코드가 채움 | Gemini는 숫자 대신 `{saving}` 같은 자리표시자로 문장을 쓰고, 코드가 계산값을 넣는다(`agents/narration.py`). 숫자를 직접 쓰거나 필수 자리표시자를 빼면 거부 → 1회 재요청 → 그래도 틀리면 코드 템플릿 문장. 자리표시자 뒤 조사(을/를 등)도 코드가 맞춘다. |
| 계약으로 연결 | 에이전트 사이 데이터는 `agents.schemas`의 모델만 쓴다. 계약 밖 필드는 거부(`extra="forbid"`), 객체는 불변(`frozen`). |
| 계약이 1차 검증 | 저축 여력 = 수입 − 지출, 기본 ≤ 예상 ≤ 최고 금리, 만기액 = 원금 + 세후 이자 같은 관계는 스키마 검증기가 막는다. 가드레일은 그 위의 의미 검증을 한다. |
| 근거 추적 | 새는 돈은 거래 ID, 혜택은 출처 문서·기준일, 계획의 각 행동은 `ref_id`로 앞 단계 결과를 가리킨다. 가드레일이 이것으로 대조한다. |
| Gemini 구조화 출력 | LLM 응답 스키마로 같은 Pydantic 모델(`model_json_schema()`)을 넘긴다. 파싱 실패는 재시도 1회 후 오류. |

## 에이전트별 입력 · 출력 · 도구

### 1. 지출 분석

| 항목 | 내용 |
|---|---|
| 입력 | `SpendingInput` — `UserProfile`, 분석 기간(기본 최근 3개월) |
| 출력 | `SpendingAnalysis` — 월 수입, 월 지출, 저축 여력, 카테고리별 지출, 새는 돈 목록(`Leak`) |
| 도구 | `get_user_profile(user_id)` → BigQuery `synthetic_users`<br/>`get_monthly_spending(user_id, months=3)` → 월평균 수입·지출, 카테고리별 월평균 (SQL, `SpendingSummary`)<br/>`find_leaks(user_id, months=3)` → 규칙으로 후보 추출 (`list[Leak]`): 같은 분류 구독 중복, 심야(21~03시) 배달·쇼핑 월 2회 이상, 1만 원 이하 결제 월 8회 이상(카페·식비·생활만)<br/>Gemini → 후보 중 새는 돈 판정, 줄일 수 있는 금액 추정, 이유 문장 |
| LLM 범위 | 금액·횟수·줄일 수 있는 금액은 SQL·규칙 값을 그대로 쓴다. Gemini는 새는 돈 TOP 3의 설명(`reason`)·줄이는 방법(`tip`)·요약(`summary`) 문장만 쓴다. |
| 구현 | `agents/spending.py` `analyze_spending(profile, months=3)` |

### 2. 혜택 탐색 (지출 분석과 병렬)

| 항목 | 내용 |
|---|---|
| 입력 | `BenefitInput` — `UserProfile`, 추가 관심사(선택, 예: 월세·교통비) |
| 출력 | `BenefitSearchResult` — 혜택 목록(`Benefit`): 유형, 자격(충족/확인 필요/미충족), 월 환산 금액, 줄여 주는 지출 카테고리, 미충족 조건, 출처 문서 |
| 도구 | MCP `search_policies(query, top_k)` → `gemini-embedding-001`(768차원) 쿼리 임베딩 + BigQuery `VECTOR_SEARCH`(`youth_policy_embeddings`, 코사인, 진행 중인 정책만)<br/>쿼리 3개를 병렬로: 프로필(지역·나이·고용·소득·주거), 목표(전세 보증금 등), 자산형성(고정) → 순위대로 번갈아 합치고 같은 이름은 하나만<br/>나이 범위는 코드 판정, 나머지 자격은 Gemini(temperature 0)가 원문과 프로필을 대조해 eligible / needs_check / ineligible |
| 구현 | `agents/benefits.py`, 정책 데이터 `manage.py ingest_youth_policies` → `manage.py embed_youth_policies` |
| LLM 범위 | 나이는 규칙. 혼인·소득 분위·무주택 여부처럼 데이터에 없는 조건은 `needs_check`로 두고 `unmet_conditions`에 적는다. 월 환산 금액은 원문에 월 금액이 적힌 경우만(대출·이자 지원은 0, 상한 100만 원). Gemini 실패 시 모두 `needs_check`. |

### 3. 상품 비교 (지출 분석 뒤)

| 항목 | 내용 |
|---|---|
| 입력 | `ProductInput` — `UserProfile`, `SavingsGoal`, `SpendingAnalysis` |
| 출력 | `ProductComparison` — 기준 월 납입액, 후보 최대 5개(`ProductCandidate`: 기본·최고·예상 금리, 만기 세후 수령액, 우대조건별 충족 가능 여부), 추천 상품 코드 |
| 도구 | `search_savings(months, monthly_amount, age)` → `list[SavingsOffer]`. 기존 `savings.services.list_savings_by_term` 재사용, 월 한도(`max_limit`) 초과·가입 나이 조건(`join_member` 문구) 불일치 제외, 기본·최고 금리 세후 이자 계산<br/>`get_saving_conditions(codes)` → BigQuery `saving_conditions` (적금 60개의 `spcl_cnd`·`etc_note`를 Gemini로 한 번 구조화: 월 최소·최대 납입액, 가입 기간, 우대 조건 목록[유형·우대 금리·금액/건수/나이 기준·중복 불가 그룹·대체 경로])<br/>`agents.calculator.savings_interest` / `after_tax` → 단리·월복리 이자, 일반과세 15.4% (이자소득세 14% + 지방소득세 1.4%, 세목별 10원 미만 버림)<br/>`agents.conditions` → 우대 조건 유형별 **규칙 판정** (LLM 아님): 급여 이체액·카드 사용액·자동이체 건수·나이를 기준과 비교, 가입 설정만으로 채우는 조건(마케팅 동의·비대면·납입 유지)은 충족, 신규 고객·이벤트 등은 확인 필요 |
| 기준 월 납입액 | `min(목표에 필요한 월 금액, max(0, 저축 여력) + 새는 돈 TOP 3 절감액)`을 만 원 단위로 내림. 월 한도가 더 작은 상품은 후보에서 뺀다. |
| 저축 기간 | 금감원 옵션(1·3·6·12·24·36개월) 중 목표 기간을 넘지 않는 가장 긴 기간 |
| 실제 받을 금리 | 기본 금리 + 충족 가능한 우대 합. 중복 불가 그룹은 가장 큰 것 하나, 대체 경로(신규/기존 고객)는 어느 쪽인지 모르므로 **작은 경로 합**(보수적), 합계 상한·최고 금리로 자른다. 세후 이자·만기 수령액은 계산기, 추천은 만기 수령액이 가장 큰 상품. |
| LLM 범위 | 요청 시점에는 Gemini가 추천 이유 문장(자리표시자)만 쓴다. 우대 조건 해석은 배치(`manage.py extract_saving_conditions`)에서 한 번만. |
| 구현 | `agents/products.py` `compare_products(profile, goal, spending)` |
| 주의 | 현재 12개월 최고 금리 상위(7.0%)가 아동 전용 상품이다. 가입 대상 제한 상품은 후보에서 빼야 한다. |

### 4. 플래너

| 항목 | 내용 |
|---|---|
| 입력 | `PlannerInput` — 프로필, 목표, 앞 세 결과, (재작성 시) 가드레일 이슈 목록 |
| 구현 | `agents/planner.py` `make_plan` — 행동 순서는 코드가 정한다: 월급날 적금 자동이체 → 혜택 신청 → 새는 돈 줄이기(아끼는 금액 큰 순). 목표 시점 예상 금액·목표까지 개월은 계산기, Gemini 는 행동 제목·설명·요약만 (자리표시자) |
| 출력 | `SavingsPlan` — 월 목표 저축액, 실행 순서가 있는 행동 목록(지출 줄이기·혜택 신청·적금 가입), 목표 기간 끝 예상 금액, 달성 여부, 달성까지 개월, 요약 |
| 도구 | `simulate_goal(monthly, months, rate, rate_type)` → 월별 누적액, 달성 개월 (Python)<br/>Gemini → 행동 우선순위, 지출 카테고리와 혜택 연결, 사용자 말투의 요약 문장 |
| LLM 범위 | Gemini가 고른 행동과 금액으로 계산기를 돌려 `projected_amount`·`achieves_goal`을 채운다. 목표를 못 이루면 기간 연장이나 목표 조정을 제안한다. |

### 5. 가드레일

| 항목 | 내용 |
|---|---|
| 입력 | `GuardrailInput` — 플래너 입력 전체 + `SavingsPlan` |
| 출력 | `GuardrailResult` — 판정(`pass`/`revise`/`block`), 이슈 목록(규칙 ID, 심각도, 위치, 메시지), 고지 문구. `UserPlan.guardrail`·`revisions` 로 응답에 포함 |
| 구현 | `agents/guardrail.py` `check` — 규칙 검사(결정적) + Gemini 검사(사용자에게 보이는 생성 문장이 투자 권유·결과 보장으로 읽히는지, temperature 0) |
| 판정 | `error` 가 있으면 한 번 고친다: 지출·추천 이유 문장은 계산값만 쓴 템플릿 문장으로 바꾸고, 실행 계획은 이슈 목록을 붙여 플래너를 다시 돌린다. 다시 검사해 `error` 가 남으면 `block` (화면은 계획 대신 안전 안내). `warning` 만 있으면 `pass`. `block` 결과는 캐시하지 않는다. |
| 검사 대상 | 지출 요약, 새는 돈 이유·팁, 추천 이유, 행동 제목·설명, 계획 요약. 정책 이름·은행명 같은 원천 데이터는 대상이 아니다. |

| 규칙 ID | 심각도 | 확인 내용 |
|---|---|---|
| `NUM_TARGET_FEASIBLE` | error | 월 목표 저축액 ≤ 저축 여력 + TOP 3 절감액 + 받을 수 있는 혜택 합 |
| `NUM_PROJECTION` | error | `projected_amount`를 계산기로 다시 계산해 1,000원 이내로 일치 |
| `REF_EXISTS` | error | 모든 행동의 `ref_id`가 앞 단계 결과에 존재 |
| `BENEFIT_INELIGIBLE` | error | `ineligible` 혜택을 신청 행동으로 넣지 않음 |
| `BENEFIT_NEEDS_CHECK` | warning | `needs_check` 혜택 신청 행동은 "확인"이 필요하다고 밝힘 |
| `TEXT_FORBIDDEN` | error | "무조건"·"수익 보장"·"원금 보장"·"확정 수익" 같은 오인 표현 (정규식) |
| `TEXT_SECURITIES` | error | 주식·코인·ETF·펀드·특정 종목명 언급 (정규식, 은행 법인명 '주식회사'는 제외) |
| `TEXT_NUMBERS` | error | 문장 속 금액이 결과의 계산값(과 연간·합계·부족분)에 있음 |
| `PRIVACY_PII` | error | 사용자·거래 ID, 전화번호, 이메일, 주민번호가 문장에 없음 |
| `TEXT_ADVICE_LLM` | error | Gemini 가 투자 권유·결과 보장으로 읽힌다고 판정한 문장 |
| `LLM_CHECK_SKIPPED` | warning | Gemini 검사 실패 (규칙 검사만 적용) |

고지 문구는 항상 붙인다: 공시 기준 금리·가입 시점 변동, 우대 금리 조건부, 혜택 자격은 운영 기관 확인, 권유 아님.
상품 원천 재조회(`PRODUCT_SOURCE`)와 가입 자격(`PRODUCT_ELIGIBLE`)은 상품 비교 에이전트가 BigQuery 값으로 계산하고 계약 검증기가 막으므로 가드레일에서 다시 하지 않는다.

## 직접 입력 모드 (`POST /api/quick-plan`, `GET /api/quick-plan/stream`)

부스에서 심사위원이 직접 써 보는 경로. 나이·지역(제주시/서귀포시/제주 외)·월 소득·목표 금액·목표 기간만 받는다 (`agents/quick.py`).

- 거래 내역이 필요 없는 두 에이전트만: 혜택 탐색 ∥ 상품 비교 (MCP 도구, 진행 이벤트는 실행 계획과 같은 SSE 형식)
- 월 납입액 = 목표 금액 ÷ 기간(만 원 올림), 단 월 소득의 절반까지 (가정, 화면에 그대로 보여 줌)
- 카드 실적·자동이체 우대 조건은 거래 내역이 없어 '확인 필요' (`SpendingAnalysis.transactions_known=False`), 예상 금리에 넣지 않는다
- 추천 이유 문장은 가드레일 문장 규칙(금칙어·투자상품·개인정보)으로 검사, 걸리면 계산값만 쓴 문장
- 지출 분석·플래너·가드레일 전체 검사는 돌리지 않는다 (거래 내역이 없어서)

## 탐나는전 절약 제안 (`agents/local_currency.py`)

- 정책(2026-12-01 제주도 발표 확인): 연매출 10억 원 이하 가맹점 결제액 10% 포인트 적립, 월 결제 한도 100만 원 (2026년 12월은 200만 원). 바뀌면 `POLICIES`만 고친다.
- 대상: 외식·카페·장보기 월평균 지출. 대형마트·하나로마트·프랜차이즈(매출 10억 초과·직영점 가능성)와 배달앱·온라인은 보수적으로 뺀다.
- MCP 도구 `estimate_local_currency` 가 1단계 데이터 조회에서 같이 돈다 → `SpendingAnalysis.local_currency`, 플래너 행동 `use_local_currency`(ref `tamnajeon`, 가드레일 REF_EXISTS 확인)
- 프랜차이즈 매장도 직영점·매출 기준 초과 가능성이 있어 뺀다. 넣은 가맹점·뺀 가맹점을 결과(`included_merchants`·`excluded_merchants`)와 화면에 보여 준다.
- 실측(프랜차이즈 제외 후): 하늘 월 1만 5,680원, 은별 1만 3,256원, 바다 1만 7,870원

## 화면에 근거를 남기는 숫자

| 숫자 | 근거 (응답 필드) |
|---|---|
| 적금 월 납입액 | `products.deposit_basis`: 저축 여력 + 새는 돈 TOP 3 절감액 = 모을 수 있는 돈 → 만 원 단위 버림, 또는 목표 ÷ 기간(만 원 올림) 중 작은 쪽 (`limited_by`) |
| 목표까지 개월 | `plan.months_to_goal` 은 **지금부터 전체 개월**. 플래너 문장이 '더 걸린다'로 쓰면 거부하고 다시 쓰게 한다 |
| 자격 확인 전 혜택 금액 | `plan.actions[].conditional=true` → 화면에 '자격 충족 시'. 월 저축 목표·합계에는 넣지 않는다 |
| 탐나는전 적립액 | `spending.local_currency`: 대상 지출 항목, 넣은·뺀 가맹점, 정책(적립률·한도·기준일·출처) |

## 속도·데모 모드·적금 목록 정리 (12/2)

- **빠른 모델**: 지출 설명 문장(SQL 결과 해석)과 가드레일 문장 검사(분류)는 `VERTEX_MODEL_LIGHT`(기본 `gemini-3.5-flash-lite`). 혜택 자격 판정·추천 이유·계획 문장은 `gemini-3.5-flash`. 가드레일 지시에 문제 아님/문제 예시를 넣어 계산값 문장을 결과 보장으로 오판하지 않게 했다. 페르소나 3명 전체 13~19초.
- **데모 모드** (`GET /api/users/{id}/plan/stream?demo=true`, 화면 `?demo=1`): `resilience.replay_demo` 가 시연용 스냅샷의 단계 시각을 그대로 비율만 줄여(8초) `step`·`tool` 이벤트로 다시 보내고 결과를 `source="demo"` 로 돌려준다. Gemini·BigQuery 호출 없음.
- **적금 목록**: 은행 이름에서 '주식회사' 제거, 은행마다 만기 수령액이 가장 큰 상품 하나, 제주은행 상품이 조건에 맞으면 5개 안에 넣고 맨 앞에 둔다(추천은 계산값 그대로). 후보마다 `bank_kind`(제주/지방/인터넷/시중), `online_signup`(인터넷·스마트폰 가입 가능) 표시.
- **직접 입력**: 주거 형태·혼인 여부·가구원 수 추가. 혜택 판정에 무주택 여부(세입자), 가구원 수별 2026년 기준 중위소득과 월 소득 비율(코드 계산, `benefits.MEDIAN_INCOME_2026`)을 넘긴다. 예: 27세·월 250만 원·1인 월세 기준 확인할 조건 18개 → 6개.

## 소득 판정: 페르소나에도 같은 로직 (12/2)

- `synthetic_users` 에 `marital_status`·`household_size`·`household_income`(가구 월 소득, 1인 가구는 비움) 추가: 하늘·은별 미혼 1인, 바다 미혼 4인 가구(가구 월 650만 원).
- 가구 소득 비율 = 가구 월 소득(없으면 1인 가구일 때만 본인 실수령액) ÷ 가구원 수별 2026 기준 중위소득. 여러 명이 사는데 가구 소득을 모르면 비율을 주지 않는다.
- Gemini 는 정책의 '가구 기준 중위소득 N% 이하' 에서 N 만 뽑고(`median_income_limit`), 비교는 코드(`benefits._income_rule`): 기준보다 10%p 넘게 높으면 해당 없음, 넘게 낮으면 소득 조건 충족(남은 조건이 없으면 받을 수 있음), 그 사이는 확인 필요. 원가구(부모) 소득 조건은 판정하지 않는다. 같은 입력에 판정이 흔들리던 문제를 없앴다.
- 개인 소득 상한(총급여 얼마 이하)용으로 '본인 연 소득(추정) = 월 실수령액 × 12' 를 넘긴다.
- 신규 가입이 끝난 정책은 `benefits.CLOSED_TO_NEW` (청년도약계좌: 2025-12-31 종료, 후속 청년미래적금) 로 해당 없음 + 이유.
- 플래너: 자격이 확인된 정부 매칭 저축(월 금액이 원문에 없는 것) 하나를 첫 행동으로 넣는다 (금액 0, 합계 제외).
- 결과(확인 필요 개수): 하늘 7→2, 은별 7→4, 바다 5→1 (청년미래적금 받을 수 있음).
- 같은 사업 합치기: `benefits.program_key` 가 괄호·연도·'사업'·'운영'·'지원'·'한시'·'특별' 을 뺀 이름으로 같은 사업을 묶는다 (예: '(국토부) 26년 청년월세 지원사업'·'청년월세 지원'·'청년월세 한시 특별지원' → 하나, '청년내일저축계좌사업'·'청년내일저축계좌 운영' → 하나). 판정 전에 합쳐 같은 금액이 계획에 여러 번 들어가지 않고, 비는 판정 자리에 다른 정책이 들어온다. 사업 기간이 가장 늦게 끝나는 공고를 남긴다.
- 화면: '해당하지 않아요' 혜택에는 금액을 보이지 않는다.
- 대출·보증: `BenefitType.LOAN`. 이름에 '대출'·'보증'(보증금 제외)이 있으면 Gemini 분류와 상관없이 loan. 화면은 자격이 맞는 대출·보증을 '받을 수 있어요' 대신 '신청할 수 있는 대출·보증'(금융기관 심사 안내)으로 나누고, 다른 묶음에서는 '대출·보증' 배지를 붙인다.
- 신청 링크: 온통청년 신청 URL 이 비어 있으면 참고 사이트(`ref_url`, scheme 없으면 https)를 쓴다. 예: 청년 전월세 대출보증 → 주택금융공사.

## 새는 돈: 패턴 항목과 화면 이름 (12/2)

- TOP 3 는 그대로 줄일 수 있는 금액 순 (월 납입액·계획 숫자 기준). 금액이 작아 TOP 3 밖인 패턴은 화면의 '금액은 작아도 눈여겨볼 지출'에 따로 보여 준다.
  - **구독**: 정기 구독 전체를 한 항목('구독 4개', 월 합계)으로. 같은 분류(OTT 등)가 겹치거나 3개 이상일 때. 줄일 금액은 겹치는 분류에서 가장 비싼 하나만 남긴 나머지 (겹침이 없으면 가장 싼 구독 하나).
  - **육지 왕복 항공권** (제주만의 지출): 교통 > 항공권이 두 달에 한 번 이상이면. 줄일 금액은 도민 할인·특가 예약으로 10% (보수적 추정, 천 원 단위 내림).
- `Leak.title`: 화면 이름 (심야 배달, 심야 온라인 쇼핑, 잦은 편의점 소액 결제, 구독 4개, 육지 왕복 항공권). 계획 행동 제목에도 쓴다.
- 하늘: TOP 3 심야 배달·심야 온라인 쇼핑·잦은 편의점 소액 결제 + 패턴 구독 4개(월 5만 690원)·육지 왕복 항공권(월 14만 1,200원).

## 적금 표시 정리 (12/2)

- **상품 이름**: '카카오뱅크 AI 목표적금'처럼 상품명이 은행명으로 시작하면 은행명을 다시 붙이지 않는다 (화면 `productLabel`, 플래너 대체 문장 `product_label`).
- **월 한도**: 공시 `max_limit` 이 없으면 기타 안내(etc_note)의 '월 … 원 이하' 문구를 코드로 읽어 거른다 (`tools.monthly_limit_from_note`, 기존 Gemini 추출 `monthly_max` 와 함께). 최신 공시 60개 중 max_limit 이 빈 15개, 두 방법이 다른 것은 정규식이 못 읽은 2개뿐 (그때는 `monthly_max`). 예: 카카오뱅크 AI 목표적금 월 100만 원 → 하늘 59만 원 가능. 화면에 '월 한도' 표시.
- **옮기면 충족**: 급여이체·카드 실적·자동이체 우대는 이 은행으로 옮겨야 채워지므로 `PreferentialCondition.requires_switch`. 화면은 '충족'과 나눠 '△ 옮기면 충족'과 근거를 보이고, 내 금리에 그런 조건이 들어 있으면 알린다. 추천 이유·계획 문장 지시에도 '옮기면'이라고 쓰게 했다.
- 문장 정리: '{maturity}을(를)' → 값에 맞는 조사 하나, '약속된/보장된 금리' 는 가드레일 금지 표현.

## 탐나는전 근거 링크 (12/2)

- 결과 `LocalCurrencySaving.source_links` 에 정책 기사 링크를 싣고 화면 '근거' 아래에 보인다.
  - 12월 월 결제 한도 100만→200만 원, 적립률 10%: [제주의소리](https://www.jejusori.net/news/articleView.html?idxno=508843)·[뉴스1](https://www.news1.kr/local/jeju/6371631) (2026-12-01)
  - 연매출 10억 원 이하 소상공인 가맹점: [경향신문](https://www.khan.co.kr/article/202608041602001) (2026-08-04)
- 12월 이전 한도는 기사마다 다르다 (8월 기사 월 70만 원, 12월 기사 '100만 원에서'). 시연은 12월이라 200만 원이 적용된다. 12월 이후는 새 발표를 보고 `local_currency.POLICIES` 를 고친다.
- 은별 '외식 7만 9,500원'과 '잦은 편의점 소액 결제 7만 9,500원'은 다른 거래가 우연히 같은 합계다 (외식 20건, 편의점 1만 원 이하 38건, 3개월 합계 모두 23만 8,500원). 탐나는전 집계는 외식·커피·장보기만 본다.

## 핵심 사업 늘 판정·상품 비교 안정화 (12/2)

- **핵심 전국 사업**: `benefits.CORE_POLICY_IDS`(지금은 청년미래적금)는 의미 검색 결과와 상관없이 MCP `get_policies` 로 ID 로 가져와 판정 목록 맨 앞에 넣는다. 그전에는 검색 순위에 따라 바다에게만 나왔다. 이제 하늘(약 90%)·은별(약 84%)·바다(약 100%) 모두 가구 중위소득 200% 이하로 받을 수 있음, 계획 첫 행동. 청년내일저축계좌는 레코드마다 소득 조건이 달라(50% 이하 / 50~100%) 넣지 않았다.
- **상품 비교 안정화**: 실데이터 검사가 가끔 7개씩 깨지던 원인은 상품 비교가 시간 한도(20초)를 넘겨 대체 결과(후보 없음)가 들어간 것. 추천 이유 문장(Gemini)에만 따로 한도(`PITCH_SECONDS` 8초)를 두고, 넘기면 계산값 문장으로 바꿔 후보·추천은 남긴다.
- 혜택 탐색 한도 25초 → 30초 (자격 판정이 가끔 20초 가까이 걸림). 요청 전체 50초 한도는 그대로.
- 실데이터 검사 A0: 대체 결과가 들어가면 어느 에이전트였는지와 단계 시간을 먼저 보여 준다.

## 대출보증 시나리오로 계획·적금 맞추기 (12/2)

- **문제**: 은별의 맨 위 요약은 "대출보증 쓰면 10개월"이었다. 그런데 계획 카드는 "목표 금액까지 총 49개월", 적금은 "24개월 동안 월 61만 원"이 메인이라 서로 맞지 않았다.
- **바꾼 흐름** (`planner.housing_loan_goal`, `orchestrator._with_housing_loan`):
  - **시나리오 조건:** 2단계(지출·혜택·적금) 뒤, 보증금 목표를 적금만으로 못 이루고 전세 대출보증 자격이 있으면 대출보증 시나리오를 만든다.
  - **시나리오 계산:** 보증금의 80%를 대출로 보고, 나머지(직접 모을 돈)를 매달 모을 수 있는 최대 금액으로 모으는 개월을 구한다. 그보다 긴 가장 짧은 적금 기간을 새 목표 기간으로 한다 (원래 목표 기간 안일 때만).
  - **적금·계획:** 이 목표("전세 보증금 중 직접 모을 돈")로 적금을 다시 비교하고 계획을 만든다. 다시 비교에 실패하면 원래 목표로 계획한다.
  - **보관 위치:** `PlannerInput.housing_loan`·`SavingsPlan.loan_option` 에 원래 목표(`house_goal`), 대출 없이 적금만(`months_without_loan`)·지금 속도(`current_pace_without_loan`) 개월을 함께 둔다. `UserPlan.goal` 은 원래 목표 그대로다.
- **은별 결과**:
  - 보증금 3,000만 원 = 대출 2,400만 원 + 직접 모을 600만 원
  - 600만 원 ÷ 월 최대 61만 9,800원 ≈ 10개월 → 12개월 적금, 월 50만 원 (카카오뱅크 AI 목표적금, 만기 613만 7,480원)
  - 계획 카드는 '직접 모을 돈 600만 원 · 12개월 · 기간 안에 달성', 요약 첫 문장은 대출보증 구성이다.
  - 맨 위 요약 막대는 지금 속도 57개월 / 적금만 49개월 / 대출보증 + 적금 12개월이다.
- 청년미래적금 비교도 새 월 납입액(50만 원)·추천 적금 기준으로 다시 계산된다 (129만 3,670원 더).

## 혜택 판정 고정: 정책 조건 구조화 + 코드 판정 (12/2)

- **문제**: 요청마다 Gemini 가 사용자 정보와 정책 원문을 함께 보고 자격을 판정해, 같은 정책이 실행마다 바뀌었다 (은별의 '3만원 주택'이 해당 없음(미혼) ↔ 확인 필요, 바다는 '현재 미혼'이라 적고도 확인 필요).
- **바꾼 구조** (적금 우대 조건 `saving_conditions` 와 같은 방식):
  1. `manage.py extract_policy_requirements`: 진행 중인 정책 219개 원문을 Gemini 로 **사용자 정보 없이** 한 번 구조화해 BigQuery `policy_requirements` 에 적재 (`PolicyRequirements`).
     구조화 필드는 다음과 같다:
     - 혼인 (신혼·기혼·자녀 가구 전용)
     - 부모와 따로 거주·세대주
     - 무주택
     - 공공임대 입주자 대상·제외
     - 고용 (재직·정규직·미취업·학생·자영업)
     - 제주 안 지역
     - 가구 중위소득 %
     - 본인 연 소득 상한 (월 급여 상한은 × 12)
     - 프로필로 알 수 없는 나머지 조건 (`other_conditions`)
     - 참여 제한 (`exclusions`, 판정에 쓰지 않음)
  2. `search_policies`·`get_policies` 가 이 표를 LEFT JOIN 해 `PolicyDoc.requirements` 로 넘긴다.
  3. `agents.policy_rules.evaluate` 가 프로필과 **코드로** 비교한다. 하나라도 어긋나면 해당 없음(이유와 현재 값), 프로필로 알 수 없는 조건이 남으면 확인 필요, 아니면 받을 수 있음. 같은 입력이면 늘 같은 결과다.
  - 구조화가 없는 정책(새로 수집된 정책)만 판정 때 구조화하고, 실패하면 확인 필요.
  - 이미 구조화 필드로 판정한 문구가 `other_conditions` 에 다시 적혀 오면 뺀다. '또는'으로 이어진 다른 경로(소상공인)나 고를 주택의 기준(면적·보증금)은 확인 조건에 넣지 않는다.
- **결과** (세 명 × 3회 판정이 모두 같음):
  - 3만원 주택: 은별·바다 모두 해당 없음 (미혼)
  - 청년월세: 바다는 본가 거주로 해당 없음
  - 희망사다리 재형저축: 바다는 계약직이라 해당 없음, 하늘·은별은 '전국 평균 임금 미만' 확인 필요
  - 청년미래적금: 세 명 모두 받을 수 있음
- 거주지 판정 버그도 고쳤다: '서귀포시 동홍동'처럼 '제주'가 없는 주소도 제주, 직접 입력의 '제주 외 지역'은 제주 아님.
- 정책을 다시 수집하면 `extract_policy_requirements` 도 다시 돌린다. 시연 중 결과를 완전히 고정하려면 `?demo=1` (저장한 스냅샷을 진행 과정과 함께 재생)을 쓴다.

## 문구: 'TOP 삼'·'14회이나'·구독 횟수 (12/2)

- Gemini 는 숫자를 못 쓰게 해서 'TOP 3'을 'TOP 삼'으로 썼다. 지출 프롬프트는 '새는 돈 세 가지'로 쓰게 하고, `narration.render` 가 남은 'TOP 삼/셋'을 'TOP 3'으로 되돌리며 조사도 맞춘다 ('TOP 삼를' → 'TOP 3을').
- 조사 맞춤에 이나/나, 이라/라, 이에요/예요를 더했다 ('{count}이나' → '14회나').
- 구독은 '구독 4개'의 4가 서비스 수라 '월 4회' 라벨이 어색했다. 구독 항목은 '매달 자동 결제'로 보여 준다.

## 가구 소득 비율의 근거 표시 (12/2)

- 바다의 "가구 기준 중위소득 약 100%"가 어디서 나왔는지 보이지 않았다. `BenefitSearchResult.income_basis` 에 계산식과 가정을 한 줄로 남기고 혜택 화면 맨 위에 보여 준다.
  - 바다: "본가 거주 4인 가구, 부모 소득을 합친 가구 월 소득 650만 원(가정) ÷ 2026년 4인 기준 중위소득 649만 4,738원 = 약 100%"
  - 하늘·은별: "1인 가구라 본인 실수령액 … = 약 90% / 84%" (실수령액 기준이라 실제 소득 인정액과 다를 수 있음)
- 계산값만 추가되어 스냅샷은 같은 함수로 이 줄만 채웠다 (Gemini 결과는 그대로).

## 혜택은 금융·주거·자산형성 분야만 (12/2)

- 바다의 혜택에 청년 공공일자리사업·청년 희망이음 일자리(청년인턴)처럼 재무 목표와 관계없는 일자리 사업이 섞였다 (프로필 쿼리의 '인턴·계약직'이 일자리 사업과 가깝게 검색됨).
- MCP `search_policies` 가 분야 조건으로 거른다 (`tools.is_finance_policy` 와 같은 조건): 온통청년 분야 `주거`, 소분야 `…금융지원`(취약계층 및 금융지원), 또는 이름에 저축·적금·자산·재형·계좌·대출·보증·월세·전세·주거·주택. 분야가 '일자리'로 등록된 자산형성 사업(제주 일자리 재형저축 사업)은 이름으로 남는다.
- 거르는 만큼 벡터 검색 후보를 top_k × 5 로 넉넉히 찾는다.

## 청년미래적금 우대형 개인화 (12/2)

- 우대형(기여금 12%) 중 중소기업 재직자 조건은 다음과 같다 (KB 상품 공시, 2026-10). 회사 규모는 프로필로 알 수 없어 "회사가 중소기업이면"으로 조건부로 보여 준다:
  - 개인 소득 3,600만 원 이하
  - 가구 중위소득 150% 이하
  - 중소기업 재직
- `policy_savings.maybe_preferred` 는 정규직·계약직이고, 직업에 공공기관·공기업·공무원·대기업이 없고, 실수령 × 12 ≤ 3,600만 원이고, 가구 중위소득 150% 이하인지 본다. 해당하면 `PolicySavingsOption.preferred_extra_contribution` (= 원금 × (12% − 6%))을 채운다.
- 하늘·은별: 월 50만 원 × 36개월 기준 "회사가 중소기업이면 기여금이 108만 원 더". 바다는 공공기관 인턴이라 표시하지 않는다.
- 계산값만 추가되어 스냅샷은 같은 함수로 `policy_option` 만 다시 채웠다.

## 보증금 목표에 전월세 대출보증 반영 (12/2)

- **문제**: 은별(목표: 2년 뒤 전세 보증금 3,000만 원)의 계획이 "총 49개월 걸려요"로 끝났다. 혜택 탐색에서 "신청할 수 있는 대출·보증"으로 찾은 청년 전월세 대출보증이 계획에 쓰이지 않았다.
- **다시 계산**(`planner._housing_loan`, `SavingsPlan.loan_option`): 목표 설명에 '전세'·'보증금'이 있고, 계획만으로 목표에 못 미치고, 이름에 전세·전월세가 들어간 대출·보증 혜택이 받을 수 있음일 때만 계산한다.
  - 대출 비율은 **80%**(보수적 가정)로 둔다. 온통청년 원문에는 비율이 없고, 보도 기준 무주택 청년 특례 전세보증은 임차보증금의 90%·최대 2억 원이다. 실제 한도는 심사로 정해진다고 함께 알린다.
  - 은별: 대출 2,400만 원 → 직접 모을 돈 600만 원 → 매달 61만 원이면 **10개월**(목표 24개월 안).
  - 대출 이자는 은행마다 달라 계산에 넣지 않고, 갚아야 하는 돈이라고 밝힌다 ('지원금'·'받는다' 금지).
- **계획**: 적금 행동 다음에 대출보증 행동을 둔다 (`monthly_impact` 0, `{own}`·`{own_months}` 필수). 요약에는 `{own_amount}` 를 꼭 쓴다. 원래 계산(대출 없이 49개월)은 그대로 둔다.
- **화면**: 맨 위 요약 제목은 "은별님, 대출보증을 쓰면 직접 모을 600만 원은 10개월이면 모여요"이다. 기간 막대는 지금 속도 57개월, 계획대로 49개월, 대출보증까지 쓰면 10개월이고, 가정·유의 사항을 함께 보여 준다.

## 청년미래적금 기여금 포함 비교·모집 기간 (12/2)

- **계획 안 충돌**: "청년미래적금을 일반 적금보다 먼저"라고 하면서 월 납입액은 카카오뱅크 적금에 넣으라고 했다. 비교표에는 청년미래적금이 없어 왜 먼저인지 숫자로 보이지 않았다.
- **같은 조건 비교**(`agents/policy_savings.py`, `ProductComparison.policy_option`): 혜택(자격)과 상품(추천 적금)이 모두 나온 뒤 오케스트레이터·직접 입력이 붙인다. 청년미래적금은 36개월 만기라 일반 적금 비교표(목표 기간)에 섞지 않고, 같은 월 납입액(월 50만 원 한도)·36개월로 둘 다 다시 계산한다.
  - 청년미래적금: 기본 금리 5% 단리(은행별 우대 제외), 이자 비과세, 정부 기여금 납입액의 6%(일반형). 일반 적금: 추천 상품의 예상 금리가 36개월 이어진다고 가정, 세후 15.4%.
  - 바다(월 30만 원): 1,228만 500원 vs 카카오뱅크 1,150만 4,300원 → **77만 6,200원 더** (기여금 64만 8,000원 + 비과세 12만 8,200원).
  - 유의 사항을 함께 보여 준다: 만기를 채워야 기여금·비과세, 우대형 12%, 월 50만 원 한도로 맞춤, 목표 기간이 36개월보다 짧으면 일반 적금이 맞음.
- **모집 기간**: 2차 모집(2026-10-07~16) 신청·계좌 개설(~11/27)이 끝났고 3차는 2027년 예산 확정 뒤 공고 예정이라, 지금(12월)은 신청할 수 없다. 온통청년 데이터에는 1차 기간만 있어 모집 일정을 코드에 둔다. 자격(받을 수 있음)은 그대로 두고 `Benefit.application_note` 로 안내한다.
- **계획**: 신청 기간이면 첫 행동 "…부터 가입 신청하기", 아니면 이번 달 적금 행동 다음에 "…다음 모집 때 신청하기"로 두고 설명에 더 받는 금액(`{extra}` 필수)을 쓴다. 금액(`monthly_impact`)은 0.
- 근거: [정책브리핑 2026-09-30](https://www.korea.kr/news/policyNewsView.do?newsId=148972819), [KB Think 청년미래적금 안내](https://kbthink.com/youth-guide/youth-future-savings.html).

## 결과 화면: 한 줄 요약·먼저 끝난 카드 (12/2)

- **중간 결과**: 2단계(지출 분석·혜택 탐색·상품 비교)가 하나 끝날 때마다 SSE `partial` 이벤트(`orchestrator.PartialResult`: `section` + 그 결과 계약)를 보낸다. 화면은 끝난 카드부터 보여 주고 마지막 `result` 로 바꾼다 (가드레일이 문장을 고쳤으면 최종 결과가 우선). 데모 재생도 같은 시각에 보낸다. 직접 입력은 10초 안팎이라 보내지 않는다.
- **지금 속도**: `SavingsPlan.current_monthly_saving`(저축 여력)·`current_pace_months`(그 돈만 이자 없이 모을 때 목표까지 개월, 10년 넘으면 null). 화면 맨 위 요약이 이것과 `months_to_goal` 을 비교한다. 페르소나 기준 하늘 31→17개월, 은별 57→49개월, 바다는 기간 안 달성.
- **화면 흐름**: 페르소나를 고르면 카드 목록을 칩으로 접고 진행 영역으로 스크롤, 결과가 오면 요약 카드로 스크롤.

## 시연 안정성 (오류 복구)

| 층 | 무엇이 실패하면 | 어떻게 | 표시 |
|---|---|---|---|
| Gemini 요청 | 429·5xx | 요청 한도 20초, 2회 재시도(지수 백오프) | - |
| 에이전트 문장 | 자리표시자 규칙 위반·Gemini 실패 | 지적을 붙여 한 번 더 → 템플릿 문장 | `ai_explained=false` |
| 에이전트 단위 | 시간 한도(`AGENT_TIMEOUTS`: 지출 20초, 혜택 25초, 상품 20초, 플래너 25초, 가드레일 20초) 초과·예외 | 그 에이전트만 대체 결과 (지출: 숫자만 쓴 템플릿, 혜택: 빈 목록, 상품: 후보 없음, 플래너: 템플릿 계획, 가드레일: 규칙 검사만). 나머지 에이전트 결과는 그대로 | `degraded`, 진행 이벤트 `fallback`, "기본 결과로 대신" |
| 요청 단위 | 전체 50초 초과·데이터 조회 실패·가드레일 block | 시연용 스냅샷 (`agents/snapshots/`, 가드레일 Gemini 검사까지 정상인 결과만 `snapshot_demo` 로 저장) | `source="snapshot"`, "미리 확인해 둔 결과" |
| 브라우저 | 서버에 닿지 못함·5xx·시간 초과 | 페이지를 열 때 받아 둔 스냅샷 (localStorage) | 위와 같음 |

없는 사용자(404)와 잘못된 요청(422)은 대체하지 않는다. 대체 결과가 섞인 계획은 캐시하지 않는다.

## 데이터 계약 요약

전체 정의는 [`backend/agents/schemas.py`](../backend/agents/schemas.py). 금액은 원 단위 정수, 금리는 연 %.

| 계약 | 만드는 곳 → 쓰는 곳 | 주요 필드 |
|---|---|---|
| 요청 | API → 오케스트레이터 | 경로의 `user_id`, 쿼리·본문의 `months`·`goal_amount`·`goal_months` (`PlanRequest`). 직접 입력은 `QuickPlanRequest`(나이·지역·월 소득·목표) |
| `UserProfile` | 오케스트레이터 → 전체 | 나이, 거주지, 고용형태, 월 실수령, 월세, 차량 |
| `SpendingAnalysis` | 1 → 3·4·5 | `monthly_income`, `monthly_spending`, `savings_capacity`, `category_breakdown`, `leaks[]` |
| `Leak` | 1 | `leak_type`, `category`, `monthly_amount`, `reducible_amount`, `reason`, `evidence_tx_ids` |
| `BenefitSearchResult` / `Benefit` | 2 → 4·5 | `benefit_type`, `eligibility`, `estimated_monthly_value`, `related_categories`, `unmet_conditions`, `source` |
| `ProductComparison` / `ProductCandidate` | 3 → 4·5 | `base_rate`, `max_rate`, `expected_rate`, `monthly_deposit`, `expected_maturity_amount`, `preferential_conditions[]` |
| `SavingsPlan` / `PlanAction` | 4 → 5 | `monthly_saving_target`, `actions[]`(순서·유형·월 효과·`ref_id`), `projected_amount`, `achieves_goal`, `summary` |
| `GuardrailResult` / `GuardrailIssue` | 5 → 오케스트레이터, 4(재작성) | `verdict`, `issues[]`(규칙 ID·심각도·위치), `disclaimers` |
| `UserPlan` | 오케스트레이터 → API | 위 결과 전체 + `guardrail`·`revisions`·`steps`·`tool_calls`·`degraded`·`source`(live/cache/snapshot). 직접 입력은 `QuickPlan`(혜택·적금·가정) |

예: 합성 페르소나 하늘(u001)의 지출 분석 결과

```json
{
  "user_id": "u001",
  "monthly_income": 2300000,
  "monthly_spending": 1970000,
  "savings_capacity": 330000,
  "leaks": [
    {"leak_type": "delivery", "category": "식비", "monthly_amount": 329000,
     "reducible_amount": 150000, "reason": "심야 배달이 월 14회로 외식 대비 2배 이상 비쌉니다."},
    {"leak_type": "subscription", "category": "구독", "monthly_amount": 50690,
     "reducible_amount": 31900, "reason": "OTT 2개와 음원 구독이 겹칩니다."}
  ]
}
```

## 미정 · 다음 단계

| 항목 | 상태 |
|---|---|
| 혜택 RAG | 정책 데이터 준비 완료 (12/1): `manage.py ingest_youth_policies` → BigQuery `youth_policies` 307개 (제주 202, 전국 금융·주거 105, 진행 중 219). `--export-dir ../data/policies`로 정책별 마크다운 문서 307개 생성 (git 미추적). BigQuery 벡터 검색으로 구현 완료(12/1, `youth_policy_embeddings` 307개). 12/3 Vertex AI RAG Engine 으로 바꾸려면 `tools.search_policies` 만 교체하면 된다(MCP 도구 이름·계약 유지). 알려진 한계: 행복주택 거주자의 월세 지원 판정이 공고마다 다르게 나올 수 있다(Gemini 판정). |
| 우대조건 구조화 | 완료 (60개, 조건 163개, 53초). 추출 검증: 모든 조건 충족 시 우대 합 = 공시 (최고−기본) 금리 차가 57/60 일치. 불일치 3개는 원문에 금리 없음(아동 상품)·이벤트·기간별 차등으로 실제 금리 계산에는 영향 없음. 기간별 차등 우대는 최댓값으로 뽑혀 '기타'로 분류되면 계산에서 빠진다. 공시월이 바뀌면 배치를 다시 돌린다. |
| Gemini 모델 | `VERTEX_MODEL` 기본 `gemini-3.5-flash` (호출당 3~7초, thinking low). 요청 한도 20초·재시도 2회, 에이전트별 시간 한도와 대체 결과가 있다. 12/1 오후 429·504 가 자주 나와 데모 전 쿼터 증설 권장. |
| 오케스트레이터·API | 완료: `GET /api/users/{id}/plan/stream`(SSE)·`POST /api/users/{id}/plan`(5개 에이전트), `POST /api/quick-plan`(직접 입력). 결과 10분 캐시(대체 결과가 섞이면 캐시 안 함). 합성 데이터라 로그인 없이 공개. 스키마의 `AdvisorRequest`·`AdvisorResponse`는 초기 설계 계약으로 지금 API 는 쓰지 않는다. |
| 지연 | Cloud Run(서울) ↔ BigQuery(US) 왕복이 요청당 수백 ms씩 쌓인다. 적금 목록은 공시월 단위로 캐시 가능. |
| 개인 데이터 | 지금은 합성 데이터. 실서비스는 마이데이터 연동 후 같은 `UserProfile`·거래 형식으로 맞춘다. |
