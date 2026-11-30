# backend (Django)

## 스택
- Django 6.1 + Django REST Framework, django-cors-headers, pdm (Python 3.13, `backend/.venv`)
- 분석 데이터: Google BigQuery (`google-cloud-bigquery`)
- 린트/포맷: ruff (편집 시 훅이 자동 실행, 설정은 `pyproject.toml`)
- 테스트: pytest + pytest-django (`config.test_settings` 사용)

## 구조
```
config/settings.py       설정 (루트 .env 를 python-dotenv 로 읽음)
config/test_settings.py  pytest 전용 (.env 없이 동작)
core/                    공통 앱: BigQuery 클라이언트, health API
<app>/tests/test_*.py    앱별 테스트
```

## 규칙
- 설정값은 루트 `.env`에서 `os.environ`으로 읽는다. `settings`에 비밀값을 하드코딩하지 않는다. 새 키를 쓰면 `.env.example`에도 추가한다.
- 앱 단위로 `models.py / serializers.py / views.py / urls.py / tests/`를 둔다.
- 비즈니스 로직은 뷰가 아닌 `services.py`(또는 모델 메서드)에 둔다.
- DRF 기본 권한은 `IsAuthenticated`다. 공개 API는 뷰에 `AllowAny`를 명시한다.
- 쿼리에서 N+1을 피한다: 목록 API는 `select_related` / `prefetch_related` 확인.
- 모델 변경 시 반드시 `makemigrations`로 마이그레이션을 만들고 내용을 검토한다. 이미 커밋된 마이그레이션 파일은 수정하지 않는다.
- API 변경 시 serializer 테스트와 뷰 테스트를 함께 작성한다.

## BigQuery
- 클라이언트는 `core.bigquery.get_client()`로만 만든다. 테이블 ID는 `core.bigquery.table_id("<테이블>")`로 만든다. 프로젝트·데이터셋 이름을 하드코딩하지 않는다.
- 설정: `GCP_PROJECT_ID`, `BQ_DATASET`(기본 `don_oreum`), `GOOGLE_APPLICATION_CREDENTIALS`(선택).
- 인증: 키 경로가 비어 있으면 gcloud ADC(사용자 로그인)를 쓴다. 만료되면 사용자가 `gcloud auth application-default login`을 직접 실행해야 한다.
- 서비스 계정 키는 `backend/credentials/`에 두고 경로로만 참조한다. 키 파일은 읽거나 출력하지 않는다(훅으로 차단됨).
- 테스트에서는 실제 BigQuery를 호출하지 않는다. `core.bigquery.bigquery.Client`를 mock 한다.
- 쿼리 파라미터는 문자열 포맷팅 대신 `QueryJobConfig(query_parameters=...)`를 쓴다.

## 명령
```
pdm install                                # 의존성 설치
pdm run python manage.py runserver         # 개발 서버 (.env 에 DJANGO_SECRET_KEY 또는 DJANGO_DEBUG=True 필요)
pdm run python manage.py makemigrations    # 마이그레이션 생성
pdm run python manage.py migrate           # 마이그레이션 적용 (로컬 DB만)
pdm run ruff check . && pdm run ruff format .
pdm run pytest
```
