---
description: Django 마이그레이션을 생성하고 위험 요소를 검토 (적용은 사용자 확인 후)
argument-hint: "[앱 이름]"
---

`backend/` 에서 진행한다. 대상 앱: $ARGUMENTS (비어 있으면 전체)

1. `pdm run python manage.py makemigrations $ARGUMENTS` 실행
2. 새로 생성된 마이그레이션 파일을 읽고, 각 파일마다 `pdm run python manage.py sqlmigrate <app> <번호>` 로 SQL을 확인한다.
3. 위험 요소를 점검해 보고한다:
   - 컬럼/테이블 삭제, 이름 변경 (데이터 손실·배포 중 오류 가능)
   - 기본값 없는 NOT NULL 컬럼 추가
   - 큰 테이블의 인덱스 생성, 타입 변경 (락)
   - RunPython 의 역방향(reverse) 함수 누락
4. 요약 후 `migrate` 를 실행할지 사용자에게 묻는다. 직접 실행하지 않는다.
