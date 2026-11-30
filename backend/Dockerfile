# don-oreum 백엔드 이미지 (빌드 컨텍스트: backend/)
#   docker build -t don-oreum-backend backend
#   docker run --rm -p 8000:8000 -e PORT=8000 -e DJANGO_SECRET_KEY=... don-oreum-backend

# --- 1단계: 의존성 설치 -----------------------------------------------------
FROM python:3.13-slim AS builder

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN pip install "pdm==2.26.4"

WORKDIR /build
COPY pyproject.toml pdm.lock ./
# pdm.lock 의 운영 의존성만 해시 고정 requirements 로 내보내 별도 venv 에 설치
RUN pdm export --prod -f requirements -o requirements.txt \
    && python -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-deps -r requirements.txt


# --- 2단계: 실행 이미지 -----------------------------------------------------
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    DJANGO_SETTINGS_MODULE=config.settings \
    PORT=8000

RUN useradd --create-home --uid 1000 app

COPY --from=builder /opt/venv /opt/venv

WORKDIR /app
COPY --chown=app:app . .

# 정적 파일을 STATIC_ROOT(staticfiles/)로 모은다. 실행 중에는 WhiteNoise 가 서빙한다.
# settings 가 DJANGO_SECRET_KEY 를 요구하므로 이 단계에서만 임시 값을 쓴다(이미지에 남지 않음).
RUN DJANGO_SECRET_KEY=collectstatic-only python manage.py collectstatic --noinput \
    && chown -R app:app /app/staticfiles

USER app

EXPOSE 8000

# $PORT 를 펼치기 위해 shell 형식으로 실행하고, exec 로 uvicorn 이 PID 1 이 되게 한다(SIGTERM 수신)
CMD ["sh", "-c", "exec uvicorn config.asgi:application --host 0.0.0.0 --port $PORT"]
