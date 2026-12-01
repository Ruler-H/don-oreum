"""오케스트레이터용 MCP 클라이언트: 도구 결과를 Pydantic 계약으로 돌려준다.

기본은 같은 프로세스의 MCP 서버(agents.mcp_server)에 인메모리로 붙는다.
MCP_SERVER_URL 을 주면 원격 MCP 서버(Streamable HTTP)를 쓴다.
"""

import os
import time
from collections.abc import Callable
from typing import Any, Literal, Self

from mcp import Client

from agents.mcp_server import (
    NOT_FOUND,
    ConditionsList,
    InterestResult,
    LeakList,
    OfferList,
    PolicyList,
)
from agents.mcp_server import server as local_server
from agents.schemas import (
    Leak,
    LocalCurrencySaving,
    PolicyDoc,
    SavingConditions,
    SavingsGoal,
    SavingsOffer,
    SpendingSummary,
    UserProfile,
)


class ToolCallError(RuntimeError):
    """MCP 도구 실행 실패."""


class ToolNotFound(ToolCallError, LookupError):
    """도구가 대상(사용자 등)을 찾지 못함."""


# on_call(tool, status, seconds): 도구 호출이 시작·끝날 때 (화면에 MCP 호출을 보여 주려고)
OnCall = Callable[[str, Literal["start", "done", "error"], float | None], None]


class DonOreumTools:
    """`async with DonOreumTools() as t: await t.get_user_profile("u001")`"""

    def __init__(self, server: Any = None, *, on_call: OnCall | None = None):
        self._client = Client(server or os.environ.get("MCP_SERVER_URL") or local_server)
        self.calls: list[str] = []  # 호출한 도구 이름 (응답의 실행 기록용)
        self._on_call = on_call

    async def __aenter__(self) -> Self:
        await self._client.__aenter__()
        return self

    async def __aexit__(self, *exc) -> None:
        # MCP 클라이언트는 anyio TaskGroup 이라 본문의 예외를 ExceptionGroup 으로 감싼다.
        # 호출하는 쪽이 ToolNotFound 같은 원래 예외를 잡을 수 있게 풀어서 다시 던진다.
        try:
            await self._client.__aexit__(*exc)
        except BaseExceptionGroup as group:
            raise _first_leaf(group) from None

    async def _call(self, name: str, **arguments: Any) -> dict[str, Any]:
        self.calls.append(name)
        began = time.perf_counter()
        self._notify(name, "start", None)
        try:
            result = await self._client.call_tool(name, arguments)
        except BaseException:
            self._notify(name, "error", time.perf_counter() - began)
            raise
        self._notify(name, "error" if result.is_error else "done", time.perf_counter() - began)
        if result.is_error:
            message = " ".join(getattr(c, "text", "") for c in result.content)
            error = ToolNotFound if NOT_FOUND in message else ToolCallError
            raise error(f"{name}: {message}")
        return result.structured_content or {}

    def _notify(self, name: str, status, seconds: float | None) -> None:
        if self._on_call is not None:
            self._on_call(name, status, None if seconds is None else round(seconds, 2))

    async def get_user_profile(self, user_id: str) -> UserProfile:
        return UserProfile(**await self._call("get_user_profile", user_id=user_id))

    async def get_savings_goal(self, user_id: str) -> SavingsGoal:
        return SavingsGoal(**await self._call("get_savings_goal", user_id=user_id))

    async def get_monthly_spending(self, user_id: str, months: int) -> SpendingSummary:
        data = await self._call("get_monthly_spending", user_id=user_id, months=months)
        return SpendingSummary(**data)

    async def find_leaks(self, user_id: str, months: int) -> list[Leak]:
        data = await self._call("find_leaks", user_id=user_id, months=months)
        return LeakList(**data).leaks

    async def estimate_local_currency(self, user_id: str, months: int) -> LocalCurrencySaving:
        data = await self._call("estimate_local_currency", user_id=user_id, months=months)
        return LocalCurrencySaving(**data)

    async def search_savings(
        self, months: int, monthly_amount: int, age: int | None, limit: int
    ) -> list[SavingsOffer]:
        data = await self._call(
            "search_savings", months=months, monthly_amount=monthly_amount, age=age, limit=limit
        )
        return OfferList(**data).offers

    async def get_saving_conditions(
        self, product_codes: list[str]
    ) -> dict[tuple[str, str], SavingConditions]:
        data = await self._call("get_saving_conditions", product_codes=product_codes)
        return {(p.fin_co_no, p.product_code): p for p in ConditionsList(**data).products}

    async def search_policies(self, query: str, top_k: int) -> list[PolicyDoc]:
        data = await self._call("search_policies", query=query, top_k=top_k)
        return PolicyList(**data).policies

    async def get_policies(self, policy_ids: list[str]) -> list[PolicyDoc]:
        data = await self._call("get_policies", policy_ids=policy_ids)
        return PolicyList(**data).policies

    async def calculate_savings(
        self, monthly: int, months: int, annual_rate: float, rate_type: str | None
    ) -> InterestResult:
        data = await self._call(
            "calculate_savings",
            monthly=monthly,
            months=months,
            annual_rate=annual_rate,
            rate_type=rate_type or "단리",
        )
        return InterestResult(**data)


def _first_leaf(group: BaseExceptionGroup) -> BaseException:
    first = group.exceptions[0]
    return _first_leaf(first) if isinstance(first, BaseExceptionGroup) else first
