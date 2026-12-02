# 돈오름 (don-oreum)

**제주 청년 머니 코치.** 거래 내역에서 새는 돈을 찾고, 놓치고 있던 청년 혜택과 내게 맞는 적금을 골라, 목표까지 이번 달에 할 일을 정해 준다.
오름을 한 칸씩 오르듯 **지출 점검 → 혜택 찾기 → 적금 시작 → 이번 달 계획** 순서로 보여 준다.

| | |
|---|---|
| 배포 URL | **https://don-oreum-1027844336031.asia-northeast3.run.app** |
| 바로 열기 | 페르소나 [`/?user=u002`](https://don-oreum-1027844336031.asia-northeast3.run.app/?user=u002) · 직접 입력 [`/?mode=quick`](https://don-oreum-1027844336031.asia-northeast3.run.app/?mode=quick) · 데모 모드 [`/?demo=1`](https://don-oreum-1027844336031.asia-northeast3.run.app/?demo=1) |
| API 문서 | 로컬 `DJANGO_DEBUG=True` 일 때 `http://localhost:8000/api/docs` |
| MCP 서버 | `https://…/mcp` (Streamable HTTP), 로컬 stdio `cd backend && pdm run mcp` |
| 상세 설계 | [`docs/architecture.md`](docs/architecture.md) · 기대 결과 [`docs/persona-expectations.md`](docs/persona-expectations.md) |

> 이 서비스는 정보 제공용이며 금융 자문이 아닙니다. 합성 데이터 기반 데모입니다. 화면의 인물과 거래 내역은 실제 사람의 정보가 아닙니다.

---

## 1. 서비스 소개

### 문제

제주 청년은 소득이 낮고 월세·교통비 부담이 큰데, 받을 수 있는 청년 정책과 적금 우대 조건은 흩어져 있어 스스로 찾기 어렵다. 가계부 앱은 "얼마 썼다"까지만 보여 주고 "그래서 이번 달에 뭘 하면 되는지"는 알려 주지 않는다.

### 돈오름이 하는 일

| 단계 | 화면 | 근거 |
|---|---|---|
| 1. 지출 점검 | 월 수입·지출·저축 여력, 새는 돈 TOP 3(심야 배달·심야 온라인 쇼핑·잦은 소액 결제)와 금액이 작아도 눈여겨볼 패턴(구독 정리, 제주-육지 왕복 항공권), **탐나는전으로 결제하면 돌려받는 금액** | 최근 3개월 거래 내역 (BigQuery 집계) |
| 2. 혜택 찾기 | 받을 수 있음 / 확인 필요 / 해당 없음으로 나눈 청년 정책과 월 환산 금액 | 온통청년 청년정책 307개 벡터 검색 + 자격 판정 |
| 3. 적금 시작 | 은행마다 한 상품씩 최대 5개 비교(제주은행은 맨 앞), **내가 채울 수 있는 우대 조건만 반영한 실제 금리**와 세후 만기 수령액, 월 납입액 근거 | 금감원 금융상품한눈에 적금 60개, 우대 조건 구조화 |
| 4. 이번 달 계획 | 월급날 적금 자동이체 → 혜택 신청 → 탐나는전 결제 → 새는 돈 줄이기, 목표 달성 예측 | 위 세 결과를 합친 플래너 + 가드레일 검사 |

### 주요 기능

- **페르소나 3명**: 하늘(26, 제주시 IT 신입, 원룸 월세 1인 가구) · 은별(29, 서귀포 호텔 교대 근무, 행복주택 1인 가구) · 바다(24, 공공기관 인턴, 부모님과 4인 가구). 직접 입력과 같은 소득 판정(가구원 수별 기준 중위소득 대비 가구 소득)을 쓴다
- **정부 매칭 적금 비교**: 자격이 확인된 정부 기여금 상품(청년미래적금)은 추천 적금과 같은 월 납입액·36개월로 다시 계산해 "정부가 보태 주니 얼마 더"를 보여 준다 (바다: 77만 6,200원 더). 신청 기간이면 계획 첫 행동, 아니면 적금 다음에 "다음 모집 때 신청하기" (금액은 합계에 넣지 않음). 신규 가입이 끝난 청년도약계좌는 이유와 함께 해당 없음
- **보증금 목표 + 대출보증**: 전세 보증금 목표를 계획만으로 못 이루고 전월세 대출보증 자격이 확인되면, 보증금의 80%(보수적 가정)를 대출로 보고 직접 모을 돈과 기간을 다시 계산한다 (은별: 600만 원, 10개월). 대출은 갚아야 하는 돈이라고 함께 알린다
- **직접 입력 모드**: 나이·사는 곳·월 소득·목표 금액·기간과 주거 형태·혼인 여부·가구원 수만 넣으면 거래 내역 없이 혜택 탐색과 적금 추천을 돌린다 (부스에서 바로 써 보는 용도). 가구원 수로 2026년 기준 중위소득과 비교해 소득 조건을 판정한다
- **데모 모드** (`?demo=1`): 미리 만든 정상 결과를 원래 진행 과정(에이전트·MCP 도구 이벤트)과 함께 약 8초로 다시 재생한다. 네트워크·쿼터와 무관하고, 화면에 '데모 모드'라고 밝힌다
- **탐나는전 절약 제안**: 외식·카페·장보기 지출에 제주 지역화폐 적립률(10%, 2026-12 기준 월 결제 200만 원 한도)을 적용해 "매달 O원 돌려받아요"
- **한 줄 요약부터**: 결과 맨 위에 "은별님, 지금 속도면 57개월 → 새는 돈 줄이고 적금 들면 49개월"과 두 기간 비교 막대 (지금 속도 = 저축 여력만 이자 없이 모을 때, 백엔드 계산값)
- **에이전트가 일하는 모습을 실시간으로**: SSE 로 에이전트별 "일하는 중 / ✓ n초"와 각 에이전트가 부르는 MCP 도구 이름을 보여 주고, 오름 단계가 한 칸씩 채워진다. 지출·혜택·적금 카드는 **끝난 것부터 먼저** 보여 주고(`partial` 이벤트), 페르소나를 누르면 진행 영역으로, 결과가 오면 요약으로 화면이 옮겨 간다
- **그래프**: 카테고리별 지출은 가로 막대, 목표 기간 끝 예상 금액은 목표 대비 막대
- **틀리면 안 되는 숫자는 코드가**: 이자(단리·월복리)·세금(15.4%, 세목별 10원 미만 버림)·만기액·합계는 Python 계산기, Gemini 는 문장만 쓰고 숫자는 자리표시자로
- **가드레일**: 투자 권유·수익 보장·종목명·개인정보·지어낸 금액을 규칙 + Gemini 로 검사, 문제가 있으면 한 번 고치고 그래도 남으면 차단
- **시연 안정성**: 에이전트별 시간 한도와 대체 결과, 실패·지연 때 미리 저장한 정상 결과(스냅샷), 네트워크가 끊겨도 브라우저에 받아 둔 결과

---

## 2. 아키텍처

### 시스템 구성

```mermaid
flowchart LR
    U["브라우저<br/>React 19 · TypeScript"] -- "화면" --> SPA
    U -- "HTTPS · SSE" --> API

    subgraph RUN["Cloud Run · don-oreum (Django ASGI, 서울)"]
        SPA["React 빌드<br/>whitenoise /static"]
        API["/api<br/>django-ninja"]
        ORC["오케스트레이터<br/>5개 에이전트 · 병렬 실행"]
        MCP["MCP 서버 /mcp<br/>도구 10개"]
        API --> ORC
        ORC -- "MCP 클라이언트" --> MCP
    end

    MCP --> BQ[("BigQuery<br/>don_oreum")]
    MCP --> EMB["Vertex AI<br/>gemini-embedding-001"]
    ORC --> GEM["Vertex AI<br/>Gemini 3.5 Flash"]
    EXT["Claude Code 등<br/>외부 MCP 클라이언트"] -. "stdio · HTTP" .-> MCP

    GH["GitHub main push"] --> CB["Cloud Build<br/>검사 → 빌드 → 배포"] --> RUN
    SM["Secret Manager"] -. "DJANGO_SECRET_KEY" .-> RUN
```

- React 빌드와 Django 를 **이미지 하나**로 배포한다. 화면과 API 가 같은 주소라 CORS 가 없다.
- 에이전트는 데이터에 직접 접근하지 않고 **MCP 클라이언트로 MCP 서버의 도구를 부른다.** 같은 서버를 외부 AI 도구(Claude Code 등)도 쓸 수 있다.

### 에이전트 흐름 (이번 달 실행 계획)

```mermaid
flowchart LR
    REQ["페르소나 선택"] --> D["데이터 조회<br/>MCP 도구 5개 병렬"]
    D --> S["① 지출 분석"]
    D --> B["② 혜택 탐색"]
    D --> P["③ 상품 비교"]
    S --> PL["④ 플래너"]
    B --> PL
    P --> PL
    PL --> G{"⑤ 가드레일"}
    G -- "pass" --> RES["실행 계획 + 고지 문구"]
    G -- "revise (최대 1회)" --> PL
    G -- "block" --> SAFE["시연용 스냅샷 또는 안전 안내"]
```

- 지출 분석·혜택 탐색·상품 비교는 서로의 결과가 필요 없어 **동시에** 돈다. 상품 비교는 지출 분석의 설명 문장을 기다리지 않고 숫자만 받아 바로 시작한다.
- 오케스트레이터는 LLM 라우터가 아니라 **순서가 정해진 파이프라인**이다. 같은 입력이면 같은 경로를 타서 테스트·비용·지연을 예측할 수 있다.
- 직접 입력 모드는 거래 내역이 필요 없는 ② 혜택 탐색 ∥ ③ 상품 비교만 돌린다.

**병렬 효과** (12/1 실측, 캐시 없이 실제 BigQuery·Gemini, 페르소나 3명 × 2회 중앙값, `manage.py bench_plan`)

| 구간 | 순서대로 | 병렬 | 단축 |
|---|---|---|---|
| 지출 분석·혜택 탐색·상품 비교 | 17.3초 | 9.9초 | 43% |
| 전체 | 31.6초 | 22.3초 | 29% |

12/2 지출 설명·가드레일 문장 검사를 Flash-Lite 로 바꾼 뒤 페르소나 3명 전체 13~19초 (지출 분석 1.6~2.8초, 가드레일 약 1초).

---

## 3. 에이전트

| 에이전트 | 하는 일 | 쓰는 MCP 도구 | Gemini 가 하는 일 | 실패·지연 때 |
|---|---|---|---|---|
| ① 지출 분석 | 월 수입·지출·저축 여력, 새는 돈 TOP 3, 탐나는전 절약액 | `get_monthly_spending`, `find_leaks`, `estimate_local_currency` | 새는 돈 이유·팁·요약 **문장** (숫자는 자리표시자) | 숫자만 쓴 템플릿 문장 |
| ② 혜택 탐색 | 청년 정책 검색(쿼리 3개 병렬) → 나이 규칙 → 자격 판정 | `search_policies` (임베딩 + BigQuery `VECTOR_SEARCH`) | 정책 원문과 프로필을 대조해 받을 수 있음 / 확인 필요 / 해당 없음 | 빈 목록 |
| ③ 상품 비교 | 월 한도·나이·기간에 맞는 적금 → 우대 조건 **규칙 판정** → 실제 금리·세후 만기액 | `search_savings`, `get_saving_conditions`, `calculate_savings` | 추천 이유 문장 | 후보 없음 (플래너는 금리 0%로 계산) |
| ④ 플래너 | 행동 순서(적금 자동이체 → 혜택 신청 → 탐나는전 → 새는 돈) 결정, 목표 달성 예측 | (앞 단계 결과) | 행동 제목·설명·요약 문장 | 템플릿 계획 |
| ⑤ 가드레일 | 숫자 재계산, 근거(`ref_id`) 확인, 금칙 표현·투자상품·개인정보·지어낸 금액 검사 | (앞 단계 결과) | 문장이 투자 권유·결과 보장으로 읽히는지 판정 (temperature 0) | 규칙 검사만 |
| 오케스트레이터 | 단계 순서·병렬 실행, 에이전트별 시간 한도, 진행 이벤트(SSE) | MCP 클라이언트 | - | 전체 50초 초과·데이터 실패·block → 스냅샷 |

**MCP 도구 10개** (모두 읽기 전용, 결과는 Pydantic 계약)

| 도구 | 내용 |
|---|---|
| `get_user_profile` · `get_savings_goal` | 프로필(나이·거주지·고용·월 실수령·급여일·주거), 저축 목표 |
| `get_monthly_spending` | 최근 N개월 월평균 수입·지출·카테고리별 지출·카드 실적·자동이체 건수 |
| `find_leaks` | 새는 돈 후보 (겹치는 구독, 심야 배달·쇼핑, 잦은 소액 결제) 와 줄일 수 있는 금액 |
| `estimate_local_currency` | 탐나는전 적립 대상 지출과 월 적립액 |
| `search_savings` | 기간·월 납입액·나이에 맞는 적금 (월 한도 초과·가입 나이 불일치 제외) |
| `get_saving_conditions` | 우대 조건 구조화 데이터 (유형·우대 금리·기준 금액/건수/나이) |
| `search_policies` | 청년정책 의미 검색 |
| `calculate_savings` | 단리·월복리 만기 이자, 세후 이자, 만기 수령액 |

### 신뢰를 지키는 장치

| 장치 | 내용 |
|---|---|
| 숫자는 코드가 계산 | 합계·이자·세금·목표 시뮬레이션은 SQL 과 Python 계산기(`agents/calculator.py`). Gemini 는 분류·조건 해석·문장만 |
| 문장 속 숫자도 코드가 채움 | Gemini 는 `{saving}` 같은 자리표시자로 쓰고 코드가 계산값을 넣는다. 숫자를 직접 쓰면 거부 → 1회 재요청 → 템플릿 |
| Pydantic 계약 | 에이전트 사이 데이터는 계약 모델만 (`extra="forbid"`, 불변). 저축 여력 = 수입 − 지출, 만기액 = 원금 + 세후 이자 같은 관계를 검증기가 막는다 |
| 가드레일 | 규칙 검사 9가지(오인 표현·투자상품·종목명·개인정보·지어낸 금액·목표 가능액·예상 금액 재계산·근거 확인·혜택 자격) + Gemini 문장 검사 |
| 고지 | 정보 제공용·금융 자문 아님, 합성 데이터, 공시 기준 금리, 우대 금리 조건부, 혜택 자격은 기관 확인 |
| 오류 복구 | Gemini 요청 20초·재시도 2회 → 에이전트별 시간 한도·대체 결과 → 요청 단위 스냅샷 → 브라우저에 받아 둔 스냅샷 |

---

## 4. 데이터

| 데이터 | 출처 | 규모 (기준) | BigQuery 테이블 |
|---|---|---|---|
| 적금 상품·금리 옵션 | 금융감독원 금융상품한눈에 Open API | 60개 상품, 182개 옵션 (공시월 2026-11) | `saving_products`, `saving_options` |
| 적금 우대 조건 | 위 상품의 우대 조건 원문을 Gemini 로 한 번 구조화 | 60개 상품, 조건 163개 | `saving_conditions` |
| 청년정책 | 온통청년 청년정책 Open API (제주 + 전국 금융·주거) | 307개, 임베딩 768차원 | `youth_policies`, `youth_policy_embeddings` |
| 사용자·거래 | **합성 데이터** (페르소나 3명) | 3명, 거래 598건 (2026-09 ~ 2026-11) | `synthetic_users`, `synthetic_transactions` |
| 탐나는전 정책 | 제주특별자치도 발표 (2026-12-01 확인) | 적립률 10%, 월 결제 한도 100만 원 (12월 200만 원) | 코드 (`agents/local_currency.py`) |

청년정책 적재: `manage.py ingest_youth_policies` → `embed_youth_policies`. 우대 조건 구조화: `manage.py extract_saving_conditions`.

---

## 5. 기술 스택

| 영역 | 스택 |
|---|---|
| 프론트엔드 | React 19, TypeScript 7, Vite 8, Pretendard · Vitest + Testing Library · oxlint + Prettier (npm, Node 24) |
| 백엔드 | Python 3.13, Django 6.1, django-ninja, uvicorn(ASGI), whitenoise (pdm) |
| 에이전트 | Pydantic 계약, MCP Python SDK (서버·클라이언트), asyncio 병렬, SSE |
| AI | Vertex AI Gemini 3.5 Flash (혜택 판정·추천 이유·계획), Gemini 3.5 Flash-Lite (지출 설명·가드레일 문장 검사), gemini-embedding-001 |
| 데이터 | Google BigQuery (`VECTOR_SEARCH` 포함) |
| 배포 | Cloud Run (asia-northeast3), Cloud Build 트리거, Artifact Registry, Secret Manager |
| 품질 | ruff, pytest + pytest-django, GitHub Actions(검사) |

---

## 6. 실행 방법

### 사전 준비

- Python 3.13 + [pdm](https://pdm-project.org), Node.js 24 + npm
- BigQuery(`don_oreum` 데이터셋)와 Vertex AI 를 쓸 수 있는 GCP 프로젝트, [gcloud CLI](https://cloud.google.com/sdk/docs/install)

```bash
git config core.hooksPath .githooks     # 커밋 메시지 형식 검사 훅
cp .env.example .env                    # 값 채우기 (아래)
gcloud auth application-default login   # 서비스 계정 키를 쓰지 않을 때
```

| `.env` 키 | 설명 |
|---|---|
| `DJANGO_DEBUG` | 로컬은 `True` (`DJANGO_SECRET_KEY` 없이 실행 가능) |
| `GCP_PROJECT_ID`, `BQ_DATASET` | BigQuery 프로젝트·데이터셋 (기본 `don_oreum`) |
| `VERTEX_LOCATION`, `VERTEX_MODEL` | 기본 `global`, `gemini-3.5-flash` |
| `GOOGLE_APPLICATION_CREDENTIALS` | 서비스 계정 키 경로. 비우면 gcloud ADC |
| `YOUTH_API_KEY` | 온통청년 API 키 (청년정책을 다시 적재할 때만) |

### 로컬 실행

```bash
# 백엔드 (http://localhost:8000)
cd backend
pdm install
pdm run migrate
pdm run dev

# 프론트엔드 (http://localhost:5173, /api 는 Django 로 프록시)
cd frontend
npm ci
npm run dev
```

브라우저에서 http://localhost:5173 을 열고 페르소나를 고르거나 "내 조건으로 해 보기"를 누른다.

### Docker (운영과 같은 이미지)

```bash
docker build -t don-oreum .
docker run --rm -p 8000:8000 -e PORT=8000 \
  -e DJANGO_SECRET_KEY=... -e DJANGO_ALLOWED_HOSTS=localhost -e DJANGO_SECURE_SSL=False \
  -e GCP_PROJECT_ID=... \
  don-oreum
```

1단계에서 React 를 빌드하고 Django 이미지에 넣는다. `.env`·자격증명은 이미지에 들어가지 않는다.

### 검사

```bash
cd backend && pdm run check          # ruff + Django 체크 + 마이그레이션 누락 + 단위 테스트 300개
cd backend && pdm run test-live      # 실제 데이터로 페르소나 기대 결과 54개 (1개는 결정 대기 xfail, ADC 필요)
cd frontend && npm run lint && npm run typecheck && npm test   # 테스트 35개
cd backend && pdm run python manage.py mcp_smoke --url https://don-oreum-1027844336031.asia-northeast3.run.app/mcp
```

---

## 7. 배포

| 항목 | 값 |
|---|---|
| URL | https://don-oreum-1027844336031.asia-northeast3.run.app |
| 서비스 | Cloud Run `don-oreum` (프로젝트 `iceu-546`, 리전 `asia-northeast3`), 최대 인스턴스 3 |
| 이미지 | `asia-northeast3-docker.pkg.dev/iceu-546/don-oreum/app:<커밋>` (React + Django) |
| 자동 배포 | `main` push → Cloud Build 트리거 `don-oreum-deploy` → [`cloudbuild.yaml`](cloudbuild.yaml): 백엔드 검사 ∥ 프론트 검사 ∥ 이미지 빌드 → 푸시 → 배포 → 확인 (약 2~3분) |
| 실행 계정 | `don-oreum-run` (BigQuery `don_oreum` 읽기, Vertex AI 사용) |
| 비밀값 | `DJANGO_SECRET_KEY` ← Secret Manager `django-secret-key` |
| 보안 | `ALLOWED_HOSTS` 는 위 URL 하나 (다른 기본 주소는 400), HTTPS 리다이렉트·보안 쿠키·HSTS |

```bash
bash infra/cloudbuild-setup.sh     # 트리거·GitHub 연결 (한 번)
gcloud builds triggers run don-oreum-deploy --region=asia-northeast3 --branch=main   # 수동 배포
bash infra/demo-day.sh up          # 시연 당일: 최소 인스턴스 1 + 데우기 (콜드 스타트 첫 요청 약 9초 방지)
bash infra/demo-day.sh down        # 시연 끝: 최소 인스턴스 0
```

---

## 8. 한계와 다음 단계

- **합성 데이터**: 사용자·거래는 합성 데이터다. 실서비스는 마이데이터 연동 후 같은 계약(`UserProfile`·거래)으로 맞춘다.
- **금리·정책 변동**: 적금 금리는 공시월(2026-11) 기준이라 가입 시점에 달라질 수 있다. 탐나는전 적립률·한도는 정책표만 고치면 된다.
- **혜택 자격**: 소득·재산·무주택 여부처럼 데이터에 없는 조건은 '확인 필요'로 남긴다. 최종 자격은 운영 기관이 판단한다.
- **탐나는전 대상**: 거래 내역에 가맹점 매출 규모가 없어 대형마트·하나로마트·배달앱을 보수적으로 뺐다.
- **Gemini 쿼터**: 호출이 몰리면 429·지연이 난다. 대체 결과와 스냅샷으로 화면은 유지되지만, 시연 전 쿼터 증설을 권한다.

---

## 디렉터리

```
frontend/            React 앱 (화면 규칙·디자인 원칙: frontend/CLAUDE.md)
backend/
  agents/            에이전트·오케스트레이터·MCP 서버/클라이언트·계약(schemas.py)·스냅샷
  savings/           적금 목록 API
  core/              BigQuery 클라이언트, health, React 서빙
  config/            Django 설정·URL·ASGI(/mcp 연결)
docs/                설계 문서, 페르소나 기대 결과, 디자인 참고
infra/               Cloud Build 트리거 준비, 시연 당일 스크립트
cloudbuild.yaml      자동 배포 파이프라인
Dockerfile           React 빌드 + Django 한 이미지
```
