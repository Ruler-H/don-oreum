"""병렬 오케스트레이션 효과 측정: 같은 계획을 순서대로 / 병렬로 만들어 응답 시간을 비교한다.

    pdm run python manage.py bench_plan                 # u001~u003, 1회씩
    pdm run python manage.py bench_plan --runs 3 --json ../data/bench.json

캐시를 쓰지 않고 실제 BigQuery·Gemini 를 호출한다 (ADC 로그인 필요, 한 번에 수 분).
순서 효과를 줄이려고 사용자마다 순차·병렬을 번갈아 돌린다.
"""

import asyncio
import json
import statistics
from pathlib import Path

from django.core.management.base import BaseCommand

from agents import orchestrator

PERSONAS = ["u001", "u002", "u003"]
STAGE2 = {"spending", "benefits", "products"}


def _stage2_span(plan: orchestrator.UserPlan) -> float:
    """2단계(지출 분석·혜택 탐색·상품 비교)가 시작해서 모두 끝날 때까지."""
    steps = [s for s in plan.steps if s.agent in STAGE2]
    return round(max(s.started_at + s.seconds for s in steps) - min(s.started_at for s in steps), 2)


class Command(BaseCommand):
    help = "실행 계획을 순서대로 / 병렬로 만들어 응답 시간을 비교한다"

    def add_arguments(self, parser):
        parser.add_argument("--users", nargs="+", default=PERSONAS)
        parser.add_argument("--runs", type=int, default=1)
        parser.add_argument("--json", dest="json_path", type=Path, help="결과를 저장할 JSON 경로")

    def handle(self, *args, users, runs, json_path: Path | None, **options):
        rows = []
        for run in range(1, runs + 1):
            for uid in users:
                for parallel in (False, True):
                    plan = asyncio.run(
                        orchestrator.run_plan(uid, parallel=parallel, use_cache=False)
                    )
                    row = {
                        "run": run,
                        "user": uid,
                        "mode": "병렬" if parallel else "순차",
                        "total": plan.total_seconds,
                        "stage2": _stage2_span(plan),
                        "steps": {s.step: s.seconds for s in plan.steps},
                    }
                    rows.append(row)
                    self.stdout.write(
                        f"{run}회 {uid} {row['mode']}: 전체 {row['total']:.1f}초 "
                        f"(2단계 {row['stage2']:.1f}초)"
                    )

        summary = summarize(rows)
        seq, par = summary["순차"], summary["병렬"]
        self.stdout.write("")
        self.stdout.write("중앙값 (Gemini 응답이 가끔 수십 초 늦어 평균 대신 중앙값)")
        self.stdout.write(
            f"  전체: 순차 {seq['total']}초 → 병렬 {par['total']}초 ({gain(seq, par, 'total')})"
        )
        self.stdout.write(
            f"  2단계: 순차 {seq['stage2']}초 → 병렬 {par['stage2']}초 ({gain(seq, par, 'stage2')})"
        )

        if json_path:
            json_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {"summary": summary, "rows": rows}
            json_path.write_text(_dumps(payload), encoding="utf-8")
            self.stdout.write(f"저장: {json_path}")


def summarize(rows: list[dict]) -> dict:
    summary = {}
    for mode in ("순차", "병렬"):
        mine = [r for r in rows if r["mode"] == mode]
        summary[mode] = {
            "runs": len(mine),
            "total": round(statistics.median(r["total"] for r in mine), 1),
            "stage2": round(statistics.median(r["stage2"] for r in mine), 1),
        }
    return summary


def gain(seq: dict, par: dict, key: str) -> str:
    return f"{round((1 - par[key] / seq[key]) * 100)}% 단축"


def _dumps(payload) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2)
