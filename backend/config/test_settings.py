"""pytest 전용 설정. .env 없이도 테스트가 돌도록 최소값만 채운다."""

import os

os.environ.setdefault("DJANGO_SECRET_KEY", "test-secret-key")
os.environ.setdefault("GCP_PROJECT_ID", "test-project")

from .settings import *

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]  # 테스트 속도용
