"""돈오름 MCP 서버: 에이전트 도구 함수를 MCP 도구로 노출한다.

- 오케스트레이터는 같은 프로세스에서 이 서버에 MCP 클라이언트로 붙어 도구를 부른다
  (agents.mcp_client).
- 외부 AI 도구(Claude Code, Gemini CLI, Antigravity 등)도 같은 도구를 쓸 수 있다.
  - HTTP: 배포된 서버의 /mcp (Streamable HTTP, stateless)
  - stdio: `pdm run mcp`

도구는 모두 읽기 전용이다. 숫자는 SQL·계산기가 만들고, 결과는 Pydantic 계약으로 돌려준다.
동기 도구는 MCP 서버가 스레드에서 실행하므로 여러 도구를 동시에 불러도 서로 막지 않는다.
"""

from collections.abc import Callable

from django.conf import settings
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import Field

from agents import tools
from agents.calculator import after_tax, savings_interest
from agents.schemas import (
    Contract,
    Leak,
    LocalCurrencySaving,
    PolicyDoc,
    SavingConditions,
    SavingsGoal,
    SavingsOffer,
    SpendingSummary,
    UserProfile,
)

NOT_FOUND = "NOT_FOUND"

server = MCPServer(
    "don-oreum",
    instructions=(
        "제주 청년 머니 코치 돈오름의 데이터 도구. "
        "합성 페르소나 u001(하늘)·u002(은별)·u003(바다)의 "
        "프로필·지출·새는 돈·탐나는전 절약액과 "
        "금감원 적금 상품·우대 조건을 조회하고 적금 이자를 계산한다. "
        "금액은 원, 금리는 연 %."
    ),
)


class NotFound(ToolError, LookupError):
    """도구 결과가 없음. 오류 메시지 앞에 NOT_FOUND 를 붙여 클라이언트가 404 로 구분한다.

    MCP 는 ToolError 의 메시지만 클라이언트에 전달한다 (그 밖의 예외는 메시지를 숨김).
    """

    def __init__(self, message: str):
        super().__init__(f"{NOT_FOUND}: {message}")


def _found[T](fn: Callable[..., T], *args: object) -> T:
    try:
        return fn(*args)
    except LookupError as exc:
        raise NotFound(str(exc)) from exc


@server.tool()
def get_user_profile(user_id: str) -> UserProfile:
    """사용자 프로필: 나이, 거주지, 직업·고용형태, 월 실수령액, 급여일, 주거, 월세, 차량,
    혼인 여부, 가구원 수, 가구 월 소득."""
    return _found(tools.get_user_profile, user_id)


@server.tool()
def get_savings_goal(user_id: str) -> SavingsGoal:
    """사용자가 정해 둔 저축 목표: 설명, 목표 금액(원), 기간(개월)."""
    return _found(tools.get_savings_goal, user_id)


@server.tool()
def get_monthly_spending(
    user_id: str, months: int = Field(default=3, ge=1, le=12)
) -> SpendingSummary:
    """최근 months 개월 월평균 수입·지출·저축 여력, 카테고리별 지출, 카드 사용액, 자동이체 건수."""
    return _found(tools.get_monthly_spending, user_id, months)


class LeakList(Contract):
    leaks: list[Leak] = Field(description="줄일 수 있는 금액이 큰 순")


@server.tool()
def find_leaks(user_id: str, months: int = Field(default=3, ge=1, le=12)) -> LeakList:
    """새는 돈 후보 (규칙): 겹치는 구독, 심야 배달·쇼핑, 잦은 소액 결제. 줄일 수 있는 금액 포함."""
    return LeakList(leaks=tools.find_leaks(user_id, months))


@server.tool()
def estimate_local_currency(
    user_id: str, months: int = Field(default=3, ge=1, le=12)
) -> LocalCurrencySaving:
    """제주 지역화폐 탐나는전 절약액: 외식·카페·장보기(대형마트 제외) 월평균 지출 × 포인트 적립률
    (현재 정책의 월 결제 한도 적용)."""
    return tools.estimate_local_currency(user_id, months)


class OfferList(Contract):
    offers: list[SavingsOffer] = Field(description="최고 우대 금리 순")


@server.tool()
def search_savings(
    months: int = Field(ge=1, le=36, description="저축 기간(개월): 1·3·6·12·24·36"),
    monthly_amount: int = Field(gt=0, description="월 납입액(원)"),
    age: int | None = Field(default=None, ge=0, le=120, description="가입 나이 조건 확인용"),
    limit: int = Field(default=10, ge=1, le=50),
) -> OfferList:
    """기간·월 납입액에 맞는 적금 (월 한도·가입 나이 필터, 기본·최고 금리 기준 만기 세후 이자)."""
    return OfferList(offers=tools.search_savings(months, monthly_amount, age=age, limit=limit))


class ConditionsList(Contract):
    products: list[SavingConditions]


@server.tool()
def get_saving_conditions(product_codes: list[str]) -> ConditionsList:
    """적금 상품들의 구조화된 우대 조건 (유형·우대 금리·기준 금액/건수/나이·중복 불가·대체 경로)."""
    found = tools.get_saving_conditions(product_codes)
    return ConditionsList(products=list(found.values()))


class PolicyList(Contract):
    policies: list[PolicyDoc] = Field(description="쿼리와 가까운 순 (진행 중인 정책만)")


@server.tool()
def search_policies(
    query: str = Field(min_length=2, description="찾을 정책 설명 (예: 제주 청년 전세 보증금 지원)"),
    top_k: int = Field(default=8, ge=1, le=30),
) -> PolicyList:
    """청년정책 의미 검색 (온통청년 제주·전국 금융·주거 정책, 임베딩 + BigQuery 벡터 검색)."""
    return PolicyList(policies=tools.search_policies(query, top_k))


@server.tool()
def get_policies(policy_ids: list[str]) -> PolicyList:
    """청년정책을 ID 로 가져온다 (진행 중인 것만). 검색과 상관없이 늘 판정할 핵심 사업용."""
    return PolicyList(policies=tools.get_policies(policy_ids))


class InterestResult(Contract):
    interest: int = Field(description="만기 세전 이자(원)")
    after_tax_interest: int = Field(description="만기 세후 이자(원, 일반과세 15.4%)")
    maturity_amount: int = Field(description="만기 수령액 = 원금 + 세후 이자")


@server.tool()
def calculate_savings(
    monthly: int = Field(ge=0, description="월 납입액(원)"),
    months: int = Field(ge=1, le=120),
    annual_rate: float = Field(ge=0, le=100, description="연 금리(%)"),
    rate_type: str = Field(default="단리", description="단리 또는 복리(월복리)"),
) -> InterestResult:
    """매달 같은 금액을 넣는 적금의 만기 이자와 수령액을 계산한다."""
    interest = savings_interest(monthly, months, annual_rate, rate_type)
    taxed = after_tax(interest)
    return InterestResult(
        interest=interest, after_tax_interest=taxed, maturity_amount=monthly * months + taxed
    )


def http_app():
    """/mcp Streamable HTTP 앱 (config.asgi 에서 Django 와 함께 띄운다).

    stateless + JSON 응답이라 Cloud Run 여러 인스턴스에서도 세션 고정 없이 동작한다.
    Host 헤더는 Django ALLOWED_HOSTS 와 같은 목록만 허용한다 (DNS rebinding 방지).
    """
    hosts = [h for h in settings.ALLOWED_HOSTS if h != "*"]
    return server.streamable_http_app(
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection="*" not in settings.ALLOWED_HOSTS,
            allowed_hosts=[*hosts, *(f"{h}:*" for h in hosts)],
            allowed_origins=[],
        ),
    )


if __name__ == "__main__":  # pdm run mcp → stdio
    import django

    django.setup()
    server.run("stdio")
