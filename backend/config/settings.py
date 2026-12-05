"""
Django settings for don-oreum backend.

설정값은 프로젝트 루트의 .env(→ .env.example 참고)에서 읽는다.
"""

import os
from pathlib import Path

import dj_database_url
from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent  # backend/
ROOT_DIR = BASE_DIR.parent  # 프로젝트 루트 (.env 위치)

# 이미 설정된 환경변수가 우선한다 (override=False)
load_dotenv(ROOT_DIR / ".env")


def env_bool(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_list(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


# --- 보안 ---------------------------------------------------------------

DEBUG = env_bool("DJANGO_DEBUG", default=False)

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = "django-insecure-local-dev-only"  # 로컬 개발 전용
    else:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY 환경변수가 필요합니다 (.env 확인).")

# 운영은 Cloud Run 서비스의 두 주소만 둔다 (DJANGO_ALLOWED_HOSTS, 배포 설정은 cloudbuild.yaml)
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")

# HTTPS (운영 기본값). Cloud Run 은 TLS 를 앞단에서 끝내고 X-Forwarded-Proto 로 알려 준다.
# 로컬에서 운영 이미지를 http 로 띄울 때는 DJANGO_SECURE_SSL=False.
SECURE_SSL = env_bool("DJANGO_SECURE_SSL", default=not DEBUG)
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = SECURE_SSL
SESSION_COOKIE_SECURE = SECURE_SSL
CSRF_COOKIE_SECURE = SECURE_SSL
# run.app 하위 주소라 하위 도메인은 포함하지 않고, 해커톤 기간에 맞춰 짧게 (1일)
SECURE_HSTS_SECONDS = 86_400 if SECURE_SSL else 0
# run.app 은 우리 도메인이 아니라 하위 도메인 포함·preload 목록 등록을 하지 않는다
SILENCED_SYSTEM_CHECKS = ["security.W005", "security.W021"]


# --- 앱 -----------------------------------------------------------------

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # third-party
    "corsheaders",
    "ninja",  # export_openapi_schema 명령 (프론트 타입 생성: frontend npm run api:types)
    # local
    "core",
    "savings",
    "agents",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",  # SecurityMiddleware 바로 다음
    "corsheaders.middleware.CorsMiddleware",  # CommonMiddleware 보다 앞에 둔다
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"


# --- 데이터베이스 ---------------------------------------------------------
# 앱 데이터(사용자·세션·admin·앱 모델)는 Django ORM 이 관리한다.
#   로컬: DATABASE_URL 미설정 → SQLite
#   배포: DATABASE_URL=postgres://USER:PASSWORD@HOST:5432/NAME (Cloud SQL 등)
# 수집·분석 데이터(금융 상품 등)는 BigQuery 에 있고 core.bigquery 로 조회한다.

DATABASES = {
    # 빈 값(DATABASE_URL=)도 미설정으로 취급해 SQLite 로 떨어지게 한다
    "default": dj_database_url.parse(
        os.environ.get("DATABASE_URL", "").strip() or f"sqlite:///{BASE_DIR / 'db.sqlite3'}",
        conn_max_age=600,  # 커넥션 재사용 (SQLite 에서는 무시됨)
        conn_health_checks=True,
    )
}


# --- 인증 / 비밀번호 -----------------------------------------------------

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]


# --- 국제화 ---------------------------------------------------------------

LANGUAGE_CODE = "ko-kr"
TIME_ZONE = "Asia/Seoul"
USE_I18N = True
USE_TZ = True


# --- 정적 파일 / 메일 -----------------------------------------------------

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"  # collectstatic 결과, whitenoise 가 서빙

# React 빌드 결과(frontend `npm run build` 의 dist).
# Docker 이미지에서는 /app/frontend_dist 에 들어간다. 있으면 정적 파일로 모으고(/static/assets/...),
# 그 밖의 경로는 core.views.spa 가 index.html 을 돌려준다.
# 시연용 스냅샷 (페르소나 정상 결과). 실패·지연 때 대신 보여 준다. manage.py snapshot_demo 로 만든다
DEMO_SNAPSHOT_DIR = Path(os.environ.get("DEMO_SNAPSHOT_DIR", BASE_DIR / "agents" / "snapshots"))
FRONTEND_DIST = Path(os.environ.get("FRONTEND_DIST", BASE_DIR / "frontend_dist"))
STATICFILES_DIRS = [FRONTEND_DIST] if FRONTEND_DIST.is_dir() else []

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

# 메일을 보내지 않는다. 개발은 콘솔, 운영은 Django 기본(SMTP, 설정 없음 → 보내려 하면 실패)
MAILERS = {
    "default": {
        "BACKEND": (
            "django.core.mail.backends.console.EmailBackend"
            if DEBUG
            else "django.core.mail.backends.smtp.EmailBackend"
        ),
    },
}


# --- CORS ----------------------------------------------------------------
# API(django-ninja) 설정은 config/api.py 에 있다.

# React(Vite) 개발 서버 기본 주소
CORS_ALLOWED_ORIGINS = env_list(
    "CORS_ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
)
# 운영은 같은 출처라 CORS 가 필요 없지만,
# HTTPS POST(admin 로그인)의 Origin 검사에 운영 주소가 필요하다
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS", ",".join(CORS_ALLOWED_ORIGINS))
CORS_ALLOW_CREDENTIALS = True


# --- Google Cloud (BigQuery / Vertex AI) ---------------------------------

GCP_PROJECT_ID = os.environ.get("GCP_PROJECT_ID", "")
BQ_DATASET = os.environ.get("BQ_DATASET", "don_oreum")
# 최신 Gemini 모델은 global 엔드포인트에서만 제공되는 경우가 있다 (us-central1 은 404)
VERTEX_LOCATION = os.environ.get("VERTEX_LOCATION", "global")
# 에이전트가 쓰는 Gemini 모델 (Vertex AI). 지연·비용을 보고 바꾼다
VERTEX_MODEL = os.environ.get("VERTEX_MODEL", "gemini-3.5-flash")
# 해석·분류처럼 가벼운 일(지출 설명 문장, 가드레일 문장 검사)에 쓰는 빠른 모델
VERTEX_MODEL_LIGHT = os.environ.get("VERTEX_MODEL_LIGHT", "gemini-3.5-flash-lite")
# 혜택 탐색 RAG 용 임베딩 모델 (Vertex AI). 바꾸면 embed_youth_policies 를 다시 돌린다
EMBEDDING_MODEL = os.environ.get("EMBEDDING_MODEL", "gemini-embedding-001")

# 온통청년 청년정책 Open API 인증키 (혜택 탐색용 정책 수집)
YOUTH_API_KEY = os.environ.get("YOUTH_API_KEY", "")
# 계획·분석 결과 캐시 시간(초). 시연 날에는 infra/demo-day.sh 가 12시간으로 늘린다
PLAN_CACHE_SECONDS = int(os.environ.get("PLAN_CACHE_SECONDS", "600"))
# 세 사람(목표를 바꾸지 않은 기본 요청) 계획은 한번 끝까지 만들어지면 이 시간 동안 고정한다.
# 다시 열어도 바로 같은 결과·같은 문장이 나오게 (부스에서 같은 사람을 다시 눌러도). 기본 12시간
PERSONA_PLAN_CACHE_SECONDS = int(os.environ.get("PERSONA_PLAN_CACHE_SECONDS", "43200"))
# 금융감독원 금융상품한눈에 Open API 인증키 (적금 상품 수집)
FSS_API_KEY = os.environ.get("FSS_API_KEY", "")
# 쿼리 1건이 스캔할 수 있는 최대 바이트 (초과 시 실행 전에 실패, 비용 보호). 기본 1GB
BQ_MAX_BYTES_BILLED = int(os.environ.get("BQ_MAX_BYTES_BILLED", str(1024**3)))

# 서비스 계정 키 경로는 상대경로면 프로젝트 루트 기준으로 해석한다.
# 비워두면 gcloud ADC(사용자 로그인)를 사용한다.
_credentials = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "")
if _credentials and not Path(_credentials).is_absolute():
    os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = str(ROOT_DIR / _credentials)
