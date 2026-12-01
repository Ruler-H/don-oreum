# don-oreum

금융감독원 공시 데이터를 바탕으로 적금 상품의 금리를 기간별로 비교해 보여주는 서비스.

## 기술 스택

| 영역 | 스택 |
|---|---|
| 프론트엔드 | React, TypeScript, Vite, Vitest + React Testing Library, ESLint + Prettier (npm) |
| 백엔드 | Python 3.13, Django 6, django-ninja, uvicorn (ASGI), whitenoise (pdm) |
| 데이터베이스 | SQLite (로컬) / PostgreSQL (배포), Django ORM |
| 분석 데이터 | Google BigQuery (금융 상품·금리 옵션) |
| AI | Google Vertex AI |
| 품질 | ruff, pytest + pytest-django |

```
frontend/   React 앱
backend/    Django API (/api/, 문서: /api/docs)
data/       로컬 데이터 (git 미추적)
```

## 실행 방법

### 사전 준비

- Python 3.13, [pdm](https://pdm-project.org), Node.js + npm
- BigQuery 접근 권한이 있는 GCP 프로젝트와 [gcloud CLI](https://cloud.google.com/sdk/docs/install)

### 1. 초기 설정

```bash
git config core.hooksPath .githooks   # 커밋 메시지 형식 검사 훅
cp .env.example .env                  # 값 채우기 (아래 참고)
gcloud auth application-default login # 서비스 계정 키를 쓰지 않을 때
```

`.env` 주요 항목:

| 키 | 설명 |
|---|---|
| `DJANGO_SECRET_KEY` | 로컬에서는 비워두고 `DJANGO_DEBUG=True`로 실행 가능 |
| `DATABASE_URL` | 비우면 `backend/db.sqlite3` 사용 |
| `GCP_PROJECT_ID`, `BQ_DATASET` | BigQuery 프로젝트·데이터셋 (기본 `don_oreum`) |
| `GOOGLE_APPLICATION_CREDENTIALS` | 서비스 계정 키 경로. 비우면 gcloud ADC 사용 |
| `VITE_API_BASE_URL` | 프론트가 호출할 API 주소 (기본 `http://localhost:8000`) |

### 2. 백엔드

```bash
cd backend
pdm install
pdm run migrate
pdm run dev        # http://localhost:8000 (API 문서: /api/docs)
```

### 3. 프론트엔드

```bash
cd frontend
npm install
npm run dev        # http://localhost:5173
```

### Docker (React + Django 한 이미지)

```bash
docker build -t don-oreum .          # 저장소 루트에서
docker run --rm -p 8000:8000 -e PORT=8000 \
  -e DJANGO_SECRET_KEY=... -e DJANGO_ALLOWED_HOSTS=localhost -e DJANGO_SECURE_SSL=False \
  -e GCP_PROJECT_ID=... -e DATABASE_URL=... \
  don-oreum
```

- 1단계에서 React를 빌드(`frontend/dist`)하고, Django 이미지에 넣어 `collectstatic`으로 모은다. 정적 파일은 WhiteNoise가 `/static/`에서, React 화면은 `/`(그 밖의 경로 포함)에서 나온다.
- 컨테이너는 `uvicorn config.asgi:application --host 0.0.0.0 --port $PORT`로 실행된다(`PORT` 기본 8000).
- `.env`와 자격증명 파일은 이미지에 포함되지 않는다. 설정은 실행 시 환경변수로 넣는다.
- 마이그레이션은 이미지가 자동 실행하지 않는다. 배포 시 `docker run ... python manage.py migrate`로 별도 실행한다.

### Cloud Run 배포

| 항목 | 값 |
|---|---|
| 서비스 | `don-oreum` (프로젝트 `iceu-546`, 리전 `asia-northeast3`) |
| URL | https://don-oreum-1027844336031.asia-northeast3.run.app |
| 이미지 | `asia-northeast3-docker.pkg.dev/iceu-546/don-oreum/app:<git 커밋>` (React + Django) |
| 실행 계정 | `don-oreum-run@iceu-546.iam.gserviceaccount.com` (BigQuery `jobUser`: 프로젝트, 읽기: `don_oreum` 데이터셋만, Vertex AI `aiplatform.user`) |
| 비밀값 | `DJANGO_SECRET_KEY` ← Secret Manager `django-secret-key` (실행 계정만 `secretAccessor`) |
| 허용 주소 | `DJANGO_ALLOWED_HOSTS` = 위 URL 하나. Cloud Run 의 다른 기본 주소(`…-du.a.run.app`)는 400 |
| HTTPS | HTTPS 리다이렉트, 보안 쿠키, HSTS 1일 (`DJANGO_SECURE_SSL`, 로컬에서 운영 이미지를 http 로 띄울 땐 `False`) |
| 공개 | 인증 없이 호출 가능, 최대 인스턴스 3 |
| 주요 API | `GET /api/savings?months=12` 적금 목록, `GET /api/users/{user_id}/analysis` 지출 분석 + 적금 추천, `POST /api/users/{user_id}/plan` 이번 달 실행 계획 (u001~u003) |
| MCP 서버 | `/mcp` (Streamable HTTP). 로컬 stdio: `cd backend && pdm run mcp` |

**자동 배포 (Cloud Build)**: `main`에 `backend/**`·`frontend/**`·`Dockerfile`·`cloudbuild.yaml` 변경이 push 되면 Cloud Build 트리거 `don-oreum-deploy`가 [`cloudbuild.yaml`](cloudbuild.yaml)을 실행한다. 백엔드 `pdm run check` ∥ 프론트 lint·typecheck·test ∥ 이미지 빌드 → (검사 통과 시) 푸시 → Cloud Run 배포(비밀값·허용 주소 설정 포함) → 허용 주소 200·다른 주소 400 확인. 약 2분. 실행 계정은 `don-oreum-deployer`.
트리거·GitHub 연결은 `bash infra/cloudbuild-setup.sh` 로 한 번 만든다 (처음엔 브라우저에서 Cloud Build GitHub 앱 승인).
GitHub Actions(`.github/workflows/ci.yml`)는 검사만 한다 (PR·push 결과를 GitHub 에서 바로 보려고).

수동 실행 (저장소 루트에서):

```bash
# 트리거를 지금 돌리기 (main 의 최신 커밋)
gcloud builds triggers run don-oreum-deploy --region=asia-northeast3 --branch=main
# 작업 트리를 배포 없이 검사·빌드만
gcloud builds submit --region=asia-northeast3 --config=cloudbuild.yaml --substitutions=_TAG=manual,_DEPLOY=false
```

- 배포 단계가 `DJANGO_SECRET_KEY`(Secret Manager)와 `DJANGO_ALLOWED_HOSTS`·`DJANGO_CSRF_TRUSTED_ORIGINS`(URL 하나)를 매번 설정한다. 그 밖의 환경변수·서비스 계정은 이전 리비전 값을 이어받는다.
- `.gcloudignore`가 `node_modules`·`.venv`·`.env`·자격증명을 업로드에서 제외한다.
- **시연 당일**: `bash infra/demo-day.sh up` (최소 인스턴스 1 + 데우기) → 끝나면 `bash infra/demo-day.sh down`. 최소 0이면 오래 쉰 뒤 첫 요청이 콜드 스타트로 수 초 더 걸린다.
- 현재 Django DB는 컨테이너 안 SQLite라 재시작하면 사라진다. 사용자·세션 데이터가 필요해지면 Cloud SQL을 붙인다.

### 검사

```bash
cd backend && pdm run check                                    # 린트 + Django 체크 + 테스트
cd frontend && npm run lint && npm run typecheck && npm test   # 린트 + 타입 + 테스트
```
