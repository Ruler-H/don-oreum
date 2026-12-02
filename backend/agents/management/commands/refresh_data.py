"""데이터 정기 갱신: 외부 OpenAPI → BigQuery (바뀐 것만 다시 처리). 자세한 흐름은 agents.refresh.

    pdm run python manage.py refresh_data                  # 정책 + 적금 + 페르소나 확인
    pdm run python manage.py refresh_data --only policies  # 정책만 (주 1회)
    pdm run python manage.py refresh_data --only savings   # 적금만 (월 1회, 공시월 같으면 건너뜀)
    pdm run python manage.py refresh_data --check-only     # 갱신 없이 페르소나 확인만
    pdm run python manage.py refresh_data --force          # 해시·공시월·행 수 검사 없이 전부 다시
    pdm run python manage.py refresh_data --baseline       # 처음 한 번: 지금 결과에 해시만 채움

Cloud Run Job(don-oreum-refresh)이 Cloud Scheduler 로 이 명령을 돈다 (infra/refresh-job-setup.sh).
수집 이상(행 수가 크게 줄어듦)이면 바꾸지 않고 실패로 끝난다 (이전 데이터 유지).
"""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from agents import refresh
from agents.management.commands.ingest_saving_products import DEFAULT_GROUPS


class Command(BaseCommand):
    help = "외부 OpenAPI(온통청년·금감원) 데이터를 BigQuery 에 갱신한다 (바뀐 것만 다시 처리)."

    def add_arguments(self, parser):
        parser.add_argument("--only", choices=["policies", "savings"], default=None)
        parser.add_argument("--force", action="store_true", help="전부 다시 처리")
        parser.add_argument("--workers", type=int, default=4, help="동시 Gemini 호출 수")
        parser.add_argument("--skip-check", action="store_true", help="페르소나 확인 건너뜀")
        parser.add_argument("--check-only", action="store_true", help="갱신 없이 확인만")
        parser.add_argument(
            "--baseline", action="store_true", help="처음 한 번: 지금 결과에 원문 해시만 채운다"
        )

    def handle(self, *args, only, force, workers, skip_check, check_only, baseline, **options):
        if baseline:
            for result in refresh.baseline():
                self.stdout.write(result.line())
            return
        if not check_only:
            try:
                if only in (None, "policies"):
                    self._policies(force, workers)
                if only in (None, "savings"):
                    self._savings(force, workers)
            except refresh.RefreshError as exc:
                raise CommandError(f"갱신 중단 (이전 데이터 유지): {exc}") from exc
        if skip_check:
            return
        changes = refresh.persona_changes()
        if not changes:
            self.stdout.write("확인: 세 사람의 혜택 판정·추천 적금이 시연용 스냅샷과 같아요.")
            return
        self.stdout.write("확인: 시연용 스냅샷과 달라진 점이 있어요 (스냅샷을 다시 만들어 커밋):")
        for line in changes:
            self.stdout.write(f"  - {line}")
        self.stdout.write(
            "  → pdm run test-live && pdm run python manage.py snapshot_demo --tries 3"
        )

    def _policies(self, force: bool, workers: int) -> None:
        if not settings.YOUTH_API_KEY:
            raise CommandError("YOUTH_API_KEY 가 설정되지 않았습니다.")
        policies, result = refresh.refresh_policies(settings.YOUTH_API_KEY, force=force)
        self.stdout.write(result.line())
        self.stdout.write(refresh.refresh_embeddings(policies, force=force).line())
        self.stdout.write(
            refresh.refresh_requirements(policies, force=force, workers=workers).line()
        )

    def _savings(self, force: bool, workers: int) -> None:
        if not settings.FSS_API_KEY:
            raise CommandError("FSS_API_KEY 가 설정되지 않았습니다.")
        result = refresh.refresh_saving_products(settings.FSS_API_KEY, DEFAULT_GROUPS, force=force)
        self.stdout.write(result.line())
        if result.skipped and not force:
            return  # 공시월이 그대로면 상품 원문도 그대로라 우대 조건도 다시 볼 필요 없다
        self.stdout.write(refresh.refresh_saving_conditions(force=force, workers=workers).line())
