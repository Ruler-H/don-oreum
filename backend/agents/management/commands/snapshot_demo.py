"""시연용 스냅샷 만들기: 페르소나의 정상 결과를 저장해 두고, 실패·지연 때 대신 보여 준다.

    pdm run python manage.py snapshot_demo            # u001~u003
    pdm run python manage.py snapshot_demo --users u002 --tries 3

캐시 없이 실제 BigQuery·Gemini 로 만들고, 가드레일 통과·대체 없음·Gemini 설명이 모두 있는 결과만
저장한다 (아니면 --tries 만큼 다시 시도). 저장 위치는 settings.DEMO_SNAPSHOT_DIR.
데이터·프롬프트를 바꾼 뒤에는 다시 만들어 커밋한다.
"""

import asyncio
import time

from django.core.management.base import BaseCommand, CommandError

from agents import orchestrator
from agents.resilience import save_snapshot, snapshot_problems

PERSONAS = ["u001", "u002", "u003"]


class Command(BaseCommand):
    help = "페르소나 정상 결과를 시연용 스냅샷으로 저장한다"

    def add_arguments(self, parser):
        parser.add_argument("--users", nargs="+", default=PERSONAS)
        parser.add_argument("--tries", type=int, default=2, help="사용자마다 최대 시도 횟수")
        parser.add_argument(
            "--pause", type=float, default=20, help="시도 사이 쉬는 시간(초). Gemini 429(쿼터) 방지"
        )

    def handle(self, *args, users, tries, pause, **options):
        failed = []
        first = True
        for uid in users:
            for attempt in range(1, tries + 1):
                if not first:
                    time.sleep(pause)
                first = False
                plan = asyncio.run(orchestrator.run_plan(uid, use_cache=False))
                if problems := snapshot_problems(plan):
                    self.stdout.write(f"{uid} {attempt}회: 저장 안 함 ({', '.join(problems)})")
                    continue
                path = save_snapshot(plan)
                self.stdout.write(f"{uid}: 저장 {path} ({plan.total_seconds:.1f}초)")
                break
            else:
                failed.append(uid)
        if failed:
            raise CommandError(f"정상 결과를 얻지 못했습니다: {failed}")
