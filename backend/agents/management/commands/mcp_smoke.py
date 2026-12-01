"""MCP 서버 점검: MCP 클라이언트로 붙어 도구 목록을 보고 도구 두 개를 실제로 부른다.

    pdm run python manage.py mcp_smoke                                   # 같은 프로세스(인메모리)
    pdm run python manage.py mcp_smoke --url http://localhost:8000/mcp   # pdm run asgi 로 띄운 서버
    pdm run python manage.py mcp_smoke --url https://<배포 주소>/mcp      # 배포 서버

오케스트레이터와 같은 클라이언트(agents.mcp_client.DonOreumTools)를 쓴다.
calculate_savings 는 계산만, get_user_profile 은 BigQuery 를 조회한다 (ADC 필요).
"""

import asyncio
import time

from django.core.management.base import BaseCommand, CommandError
from mcp import Client

from agents.mcp_client import DonOreumTools, ToolCallError
from agents.mcp_server import server as local_server

EXPECTED_TOOLS = {
    "get_user_profile",
    "get_savings_goal",
    "get_monthly_spending",
    "find_leaks",
    "estimate_local_currency",
    "search_savings",
    "get_saving_conditions",
    "search_policies",
    "get_policies",
    "calculate_savings",
}


class Command(BaseCommand):
    help = "MCP 서버에 클라이언트로 붙어 도구 목록과 호출을 점검한다"

    def add_arguments(self, parser):
        parser.add_argument("--url", help="Streamable HTTP 주소 (없으면 인메모리)")
        parser.add_argument("--user", default="u001")

    def handle(self, *args, url: str | None, user: str, **options):
        asyncio.run(self._check(url, user))

    async def _check(self, url: str | None, user: str) -> None:
        target = url or local_server
        self.stdout.write(f"연결: {url or '인메모리 (agents.mcp_server)'}")
        async with Client(target) as client:
            listed = await client.list_tools()
        names = {t.name for t in listed.tools}
        for tool in sorted(listed.tools, key=lambda t: t.name):
            self.stdout.write(f"  - {tool.name}: {(tool.description or '').splitlines()[0]}")
        if missing := EXPECTED_TOOLS - names:
            raise CommandError(f"없는 도구: {sorted(missing)}")

        async with DonOreumTools(target) as tools:
            began = time.perf_counter()
            interest = await tools.calculate_savings(300_000, 12, 4.0, "단리")
            self.stdout.write(
                "calculate_savings(30만 원 × 12개월, 연 4%): "
                f"세후 이자 {interest.after_tax_interest:,}원 "
                f"({time.perf_counter() - began:.2f}초)"
            )
            began = time.perf_counter()
            try:
                profile = await tools.get_user_profile(user)
            except ToolCallError as exc:
                raise CommandError(f"get_user_profile 실패 (BigQuery·ADC 확인): {exc}") from exc
            self.stdout.write(
                f"get_user_profile({user}): {profile.nickname} {profile.age}세 "
                f"({time.perf_counter() - began:.2f}초)"
            )
        self.stdout.write(self.style.SUCCESS(f"MCP 점검 통과: 도구 {len(names)}개"))
