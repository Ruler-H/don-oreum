# backend (Django)

## 스택
- Django + Django REST Framework, pdm
- 린트/포맷: ruff (편집 시 훅이 자동 실행)
- 테스트: pytest + pytest-django

## 규칙
- 설정값은 환경변수로 읽는다 (`django-environ` 등). `settings`에 비밀값 하드코딩 금지.
- 앱 단위로 `models.py / serializers.py / views.py / urls.py / tests/`를 둔다.
- 비즈니스 로직은 뷰가 아닌 `services.py`(또는 모델 메서드)에 둔다.
- 쿼리에서 N+1을 피한다: 목록 API는 `select_related` / `prefetch_related` 확인.
- 모델 변경 시 반드시 `makemigrations`로 마이그레이션을 만들고 내용을 검토한다. 이미 커밋된 마이그레이션 파일은 수정하지 않는다.
- API 변경 시 serializer 테스트와 뷰 테스트를 함께 작성한다.

## 명령
```
pdm install                                # 의존성 설치
pdm run python manage.py runserver         # 개발 서버
pdm run python manage.py makemigrations    # 마이그레이션 생성
pdm run python manage.py migrate           # 마이그레이션 적용 (로컬 DB만)
pdm run ruff check . && pdm run ruff format .
pdm run pytest
```
