# backend (Django)

## 스택
- Django 6.1 + django-ninja (Pydantic 스키마, OpenAPI), django-cors-headers, pdm (Python 3.13, `backend/.venv`)
- 서버: uvicorn (ASGI, `config.asgi`), 정적 파일: whitenoise
- 분석 데이터: Google BigQuery (`google-cloud-bigquery`), AI: Vertex AI (`google-cloud-aiplatform`)
- 린트/포맷: ruff (편집 시 훅이 자동 실행, 설정은 `pyproject.toml`)
- 테스트: pytest + pytest-django (`config.test_settings` 사용)
- DRF는 쓰지 않는다. `rest_framework`를 import 하지 않는다.

## 데이터 저장 위치
| 데이터 | 저장소 | 접근 |
|---|---|---|
| 사용자, 세션, admin, 앱이 쓰고 고치는 데이터(즐겨찾기, 설정 등) | Django DB (로컬 SQLite / 배포 PostgreSQL, `DATABASE_URL`) | Django ORM 모델 |
| 수집·분석 데이터(금융 상품, 금리 옵션 등), 대량 집계 | BigQuery (`GCP_PROJECT_ID`.`BQ_DATASET`) | `core.bigquery.query()` |

- BigQuery 를 Django DB(`DATABASES`)로 쓰지 않는다. BigQuery 데이터용 Django 모델도 만들지 않는다.
- 요청마다 바뀌는 쓰기 작업은 ORM 에서 한다. BigQuery 는 조회 위주로 쓰고, 적재는 수집 스크립트나 배치 작업이 맡는다.
- 두 저장소를 섞어서 쓸 때(예: 사용자 즐겨찾기 ID → BigQuery 상품 정보 조회)는 `services.py` 에서 합친다. BigQuery 테이블과 ORM 테이블은 JOIN 할 수 없다.
- PostgreSQL 전용 기능(JSONField 인덱스, ArrayField 등)을 쓰면 로컬 SQLite 와 동작이 달라질 수 있다. 쓸 때는 미리 알린다.

## 구조
```
config/settings.py       설정 (루트 .env 를 python-dotenv 로 읽음)
config/test_settings.py  pytest 전용 (.env 없이 동작)
config/api.py            NinjaAPI 인스턴스. 앱별 Router 를 여기서 등록
config/urls.py           /api/ → api.urls
core/                    공통 앱: BigQuery 클라이언트, health API
<app>/api.py             앱의 Router 와 엔드포인트
<app>/schemas.py         입력·출력 Schema (Pydantic)
<app>/services.py        비즈니스 로직
<app>/tests/test_*.py    앱별 테스트
```

## 규칙
- 설정값은 루트 `.env`에서 `os.environ`으로 읽는다. `settings`에 비밀값을 하드코딩하지 않는다. 새 키를 쓰면 `.env.example`에도 추가한다.
- 앱 단위로 `models.py / schemas.py / api.py / services.py / tests/`를 둔다. 새 앱은 `INSTALLED_APPS`, `config/api.py`의 `add_router`, `pyproject.toml`의 `known-first-party`에 등록한다.
- 엔드포인트는 얇게 유지한다. 비즈니스 로직은 `services.py`(또는 모델 메서드)에 둔다.
- 모든 엔드포인트는 `response=` 스키마를 지정한다. 모델이나 dict를 스키마 없이 그대로 반환하지 않는다. 입력도 Schema로 받는다.
- 인증: API 기본값은 공개(`auth=None`)다. 로그인이 필요한 엔드포인트(사용자 데이터 조회·변경 등)에만 `auth=django_auth`(세션 로그인 + CSRF)를 지정한다. 라우터 전체가 로그인 필요면 `Router(auth=django_auth)`로 건다.
- 오류는 `ninja.errors.HttpError(status, message)`로 반환한다.
- 엔드포인트에 `url_name=`을 붙이고, 테스트에서는 `reverse("api-1.0.0:<url_name>")`으로 URL을 찾는다.
- 쿼리에서 N+1을 피한다: 목록 API는 `select_related` / `prefetch_related` 확인.
- 모델 변경 시 반드시 `makemigrations`로 마이그레이션을 만들고 내용을 검토한다. 이미 커밋된 마이그레이션 파일은 수정하지 않는다.
- API 변경 시 엔드포인트 테스트(성공, 입력 검증 실패, 로그인 필요 엔드포인트면 인증 실패 401)를 함께 작성한다.

## BigQuery / Vertex AI
- 조회는 `core.bigquery.query(sql, params)`로 한다. 결과는 `list[dict]`다. 클라이언트를 직접 써야 할 때만 `core.bigquery.get_client()`를 쓴다. 테이블 ID는 `core.bigquery.table_id("<테이블>")`로 만든다. 프로젝트·데이터셋 이름을 하드코딩하지 않는다.
- 값은 SQL 에 `@name` 으로 쓰고 `params` 로 넘긴다. 리스트는 `IN UNNEST(@name)` 으로 받는다. f-string 에는 `table_id()` 만 넣는다.
- `SELECT *` 대신 필요한 컬럼만 조회한다. 스캔량이 비용이다. `BQ_MAX_BYTES_BILLED`(기본 1GB)를 넘는 쿼리는 실행 전에 실패한다.
- 설정: `GCP_PROJECT_ID`, `BQ_DATASET`(기본 `don_oreum`), `BQ_MAX_BYTES_BILLED`, `VERTEX_LOCATION`(기본 `global`), `VERTEX_MODEL`(기본 `gemini-3.5-flash`), `GOOGLE_APPLICATION_CREDENTIALS`(선택).
- 인증: 로컬은 개발 전용 서비스 계정 `don-oreum-local`(Vertex AI 사용자·BigQuery 작업 실행·데이터셋 쓰기)의 키를 `GOOGLE_APPLICATION_CREDENTIALS=backend/credentials/don-oreum-local.json` 으로 쓴다 (만료 없음). 운영은 Cloud Run 에 붙은 계정(`don-oreum-run`·`don-oreum-refresh`)이라 키가 없다. 운영 계정의 키는 만들지 않는다. 키 경로가 비어 있으면 gcloud ADC(사용자 로그인)를 쓰고, 만료되면 사용자가 `gcloud auth application-default login`을 직접 실행해야 한다.
- 서비스 계정 키는 `backend/credentials/`에 두고 경로로만 참조한다. 키 파일은 읽거나 출력하지 않는다(훅으로 차단됨).
- 테스트에서는 실제 BigQuery나 Vertex AI를 호출하지 않는다. 클라이언트를 mock 한다.
- BigQuery와 Vertex AI 호출은 동기 블로킹이다. `async def` 엔드포인트에서 부를 때는 `asgiref.sync.sync_to_async`로 감싼다.

## 시연 안정성 (에이전트 실패·지연)
- 에이전트마다 시간 한도(`orchestrator.AGENT_TIMEOUTS`)가 있다. 넘기거나 실패하면 그 에이전트만 대체 결과(템플릿 문장, 빈 혜택·상품 목록, 규칙만 쓴 가드레일)를 쓰고 나머지는 그대로 낸다. `UserPlan.degraded` 에 기록하고 캐시하지 않는다.
- 가드레일은 대체돼도 규칙 검사(금지 표현·투자상품 언급·개인정보·숫자 일치·근거)는 반드시 한다 (`guardrail.rules_only`). 빠지는 건 Gemini 문장 검사뿐이고 `LLM_CHECK_SKIPPED` 경고로 남아 화면이 그 사실을 알린다. Gemini 검사는 요청마다 5초 한도로 두 번까지(`guardrail.REVIEW_*`, 평소 1~2초).
- 요청 전체는 `resilience.serve_plan` 이 50초 한도를 둔다. 넘기거나 데이터 조회가 실패하거나 가드레일이 block 하면 `agents/snapshots/<user>.json`(기본 요청만)을 `source="snapshot"` 으로 돌려준다.
- 계획 결과 캐시는 인스턴스 메모리에 `PLAN_CACHE_SECONDS`(기본 600초) 동안. 세 사람의 기본 요청(목표를 바꾸지 않은 계획)은 `PERSONA_PLAN_CACHE_SECONDS`(기본 12시간) 동안 고정해 다시 열어도 같은 결과·문장이 바로 나온다 (12/5 결정). Gemini 문장이 템플릿으로 대체된 결과는 캐시하지 않는다 (다음 요청이 다시 계산). 메모리라 배포·인스턴스가 0으로 줄면 비워진다. 시연 날에는 `infra/demo-day.sh up` 이 인스턴스 1개 고정·캐시 12시간·세 사람 데워 두기(캐시될 때까지)를 한다.
- 새 에이전트·단계를 넣으면 `STEP_AGENT`·`AGENT_TIMEOUTS` 에 등록하고 대체 결과(`fallback=`)를 정한다. 없는 사용자(`ToolNotFound`)는 대체하지 않는다.

## 직접 입력 모드의 지출 (거래 내역 파일·항목별 지출)
- `POST /api/statements`: 카드사·은행 내보내기 파일(.xls·.xlsx·CSV, .xls 는 옛 엑셀·HTML 표 모두)을 머리글 이름으로 읽어(`agents/statement.py`) 가맹점을 분류한다(`agents/categorize.py`: 규칙 → 남은 가맹점 이름만 Gemini, 실패하면 '기타'). 취소·카드대금·저축 이체·최근 3개월 밖은 지출에서 뺀다. 사람 이름으로 보낸 이체는 '송금'(이름은 Gemini 로 보내지 않는다), 대출 이자는 지출, 원금 상환은 빼 둔다. 은행 내역이면 입금으로 월 수입을 찾는다(`income_txs`, 규칙만: 급여·급여 준 곳의 입금·회사·기관 입금·이자는 넣고 사람 이름·목돈·환불·받아서 바로 보낸 돈·계좌번호뿐인 입금은 뺀다 → `monthly_income`·`incomes`, 화면이 월 소득 칸을 채운다). 계좌번호·은행으로 보낸 만 원 단위 이체는 적금일 수 있어 `saving_candidates`(받는 곳·금액별 묶음, 월평균)로 따로 주고, 사용자가 고르면 화면이 '그 밖의 적금·저축'에 더한다(고르지 않으면 지출에서만 뺀다). 파일·거래는 저장·로그·캐시하지 않는다.
- `POST /api/quick-plan(/stream)` 은 지출 정보가 있든 없든 페르소나와 같은 `orchestrator.build_plan`(2~4단계)을 탄다. 1단계 데이터만 BigQuery 대신 계산한다: `transactions`(위 결과)는 `statement.summarize·leaks·local_saving`(`tools` 와 같은 순수 함수), `category_spending` 은 입력 항목, 지출 정보가 없으면 저축 여력 = 월 소득의 절반(`quick.assumed_summary`, '생활비 (가정)' 한 항목, `capacity_assumption` 으로 가정을 밝히고 분석 문장도 가정이라고 쓴다). 소득은 입력값. 지출 정보 없는 요청만 캐시한다.
- 분류 체계는 합성 데이터와 같다. 새 규칙을 넣으면 새는 돈·탐나는전 판정(세부 분류 이름)이 그대로 맞는지 `test_statement.py` 로 확인한다. 합성 거래를 카드·통장 내보내기 모양으로 바꿔 올리면 세 사람 결과와 같은 숫자가 나와야 한다.
- 이미 넣고 있는 적금: 정책 적금(`enrolled_savings`)과 그 밖의 적금 월 합계(`other_savings_monthly`, 거래 내역의 저축 이체 월평균 `saving_transfers_monthly` 로 화면이 미리 채움). 정책 적금은 혜택 판정이 '해당 없음 · 이미 가입해 넣고 있어요'로 바꿔 계획·정책 적금 비교에서 빠지고, 월 납입액은 '가입 중인 적금'으로 저축 여력에서 뺀다 (`statement.with_committed`).
- 가입 중인 적금을 목표에 포함(`include_in_goal`, 가입 월 필수)하면 목표 시점에 쌓여 있을 돈을 목표에서 빼고 '새로 모을 돈'으로 계산한다 (`agents/enrolled.py`, `quick.goal_of`). 만기가 목표 시점 이전이면 만기 수령액(규칙을 아는 청년미래적금만 이자·기여금, 나머지는 원금), 만기가 뒤이거나 없는 상품(청약통장)은 낸 원금만 넣고 잃는 혜택을 알린다. 납입액은 계속 저축 여력에서 뺀다.
- 화면의 예시 파일은 `frontend/public/samples/card-sample.csv`(하늘의 합성 카드 내역).

## 데이터 갱신 (외부 OpenAPI → BigQuery)
- 요청 때는 BigQuery 만 읽는다. 외부 OpenAPI(온통청년·금감원)는 `refresh_data` 배치만 부른다 (`agents/refresh.py`).
- 운영: Cloud Run Job `don-oreum-refresh` 를 Cloud Scheduler 가 깨운다 (정책 매주 월 04:00, 적금 매월 5일 04:30, `infra/refresh-job-setup.sh`). 배포 때 Job 이미지도 함께 바뀐다. 시연 중에는 `infra/demo-day.sh up` 이 멈춘다.
- 바뀐 것만 다시: 임베딩·자격 조건·우대 조건 표의 `source_hash`(원문·추출 지시문·모델 해시)가 같으면 이전 결과를 쓴다. 추출 지시문(`policy_rules.SYSTEM`, `extract_saving_conditions.SYSTEM`)을 고치면 해시가 바뀌어 다음 갱신 때 전부 다시 추출한다.
- 교체는 임시 표 → 복사 한 번(원자적). 행 수가 30% 넘게 줄면 바꾸지 않고 실패한다 (`--force` 로 무시).
- 갱신 뒤 세 사람 결과가 시연용 스냅샷과 달라지면 알린다 → 로컬에서 `pdm run test-live` 후 `snapshot_demo` 로 다시 만들어 커밋.
- 인증키: `YOUTH_API_KEY`, `FSS_API_KEY` (.env, 운영은 Secret Manager `youth-api-key`·`fss-api-key`).

## 명령
`backend/` 에서 실행한다. 스크립트 정의는 `pyproject.toml` 의 `[tool.pdm.scripts]` 에 있고, 목록은 `pdm run --list` 로 본다.
```
pdm install               # 의존성 설치
pdm run dev               # 개발 서버 (.env 에 DJANGO_SECRET_KEY 또는 DJANGO_DEBUG=True 필요)
pdm run asgi              # uvicorn ASGI 서버 (배포와 같은 방식, /mcp 포함)
pdm run mcp               # 에이전트 도구 MCP 서버 (stdio, 루트 .mcp.json 이 이것을 쓴다)
pdm run python manage.py mcp_smoke [--url http://localhost:8000/mcp]   # MCP 클라이언트로 도구 목록·호출 점검
pdm run test-live         # 페르소나 기대 결과 실데이터 검증 (ADC 로그인 필요)
pdm run python manage.py bench_plan --runs 2 --json ../data/bench-plan.json   # 순차 vs 병렬 응답 시간 (실제 호출, 수 분)
pdm run python manage.py snapshot_demo --tries 3   # 시연용 스냅샷 → agents/snapshots/ (데이터·프롬프트를 바꾸면 다시 만들어 커밋)
pdm run python manage.py refresh_data           # 데이터 정기 갱신: 정책·적금 수집 → 바뀐 것만 임베딩·추출 → 페르소나 확인
pdm run python manage.py refresh_data --only policies|savings   # 한쪽만 (Cloud Scheduler 가 이렇게 부른다)
pdm run python manage.py ingest_youth_policies   # 청년정책 수집 → youth_policies
pdm run python manage.py ingest_saving_products  # 금감원 적금 수집 → saving_products·saving_options (공시월 같으면 건너뜀)
pdm run python manage.py embed_youth_policies    # 정책 임베딩 → youth_policy_embeddings (전부 다시, --changed-only)
pdm run python manage.py extract_policy_requirements   # 정책 자격 조건 구조화 → policy_requirements (혜택 판정이 쓴다)
pdm run python manage.py extract_saving_conditions     # 적금 우대 조건 구조화 → saving_conditions
pdm run check             # 린트 + Django 체크 + 마이그레이션 누락 + 테스트 (완료 보고 전 필수)
pdm run test              # 테스트만 (인자 전달 가능: pdm run test core/tests -k health)
pdm run lint              # 린트·포맷 검사 / pdm run fmt: 자동 수정
pdm run makemigrations    # 마이그레이션 생성
pdm run migrate           # 마이그레이션 적용 (로컬 DB만)
pdm run python manage.py collectstatic --noinput   # 배포 전 정적 파일 수집 (whitenoise)
cd .. && docker build -t don-oreum .               # 배포 이미지 (루트 Dockerfile: React 빌드 + Django, 실행: uvicorn --port $PORT)
# 배포: main push → Cloud Build(루트 cloudbuild.yaml). 운영 설정(비밀값·허용 주소)은 cloudbuild.yaml 의 deploy 단계가 넣는다
```
- 루트 `Dockerfile` 은 `pdm.lock` 의 운영 의존성만 설치한다. 의존성을 바꾸면 `pdm.lock` 을 갱신해야 이미지에 반영된다.
- `.env`·`credentials/` 는 `.dockerignore` 로 이미지에서 제외한다. 설정은 실행 시 환경변수로 주입한다.
API 문서: DEBUG 일 때 `http://localhost:8000/api/docs`, 스키마는 `/api/openapi.json`.
