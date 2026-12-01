"""pytest 전용 설정. .env 없이도 테스트가 돌도록 최소값만 채운다."""

import os

os.environ.setdefault("DJANGO_SECRET_KEY", "test-secret-key")
os.environ.setdefault("GCP_PROJECT_ID", "test-project")

from .settings import *

# .env 의 DATABASE_URL(운영 DB 등)과 무관하게 테스트는 항상 SQLite 를 쓴다
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}

# 테스트 클라이언트는 http 로 부른다
SECURE_SSL = SECURE_SSL_REDIRECT = SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = False
SECURE_HSTS_SECONDS = 0

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]  # 테스트 속도용

# 테스트에서는 collectstatic 없이 동작하도록 manifest 저장소를 쓰지 않는다
STORAGES = {
    **STORAGES,
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
