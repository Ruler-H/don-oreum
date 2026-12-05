"""에이전트 사이에 주고받는 데이터 계약 (Pydantic).

흐름: (지출 분석 ∥ 혜택 탐색) → 상품 비교(지출 분석 후) → 플래너 → 가드레일 → 응답
설계 문서: docs/architecture.md

규칙
- 금액은 모두 원 단위 정수, 금리는 연 % (예: 3.5).
- 계약 밖 필드는 거부한다(extra="forbid"). LLM 구조화 출력이 계약을 벗어나면 바로 실패시킨다.
- 객체는 불변(frozen)이다. 다음 단계는 앞 단계 결과를 고치지 않고 새 객체를 만든다.
- 숫자 사이의 관계(저축 여력 = 수입 - 지출 등)는 검증기로 강제한다.
  가드레일 이전에 잡을 수 있는 오류는 여기서 잡는다.
"""

from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator

Won = Annotated[int, Field(description="원 단위 금액")]
NonNegWon = Annotated[int, Field(ge=0, description="원 단위 금액 (0 이상)")]
Rate = Annotated[float, Field(ge=0, le=100, description="연 금리(%)")]

TOP_LEAKS = 3  # 사용자에게 설명하는 새는 돈 개수


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# ---------------------------------------------------------------------------
# 공통 입력
# ---------------------------------------------------------------------------


class UserProfile(Contract):
    """BigQuery synthetic_users 한 행 (실서비스에서는 마이데이터·회원 정보)."""

    user_id: str
    nickname: str
    age: int = Field(ge=15, le=100)
    region: str = Field(description="거주지 (예: 제주시 노형동)")
    job: str
    employment_type: str = Field(description="정규직 / 계약직 등")
    monthly_net_income: NonNegWon
    pay_day: int = Field(ge=1, le=31)
    housing_type: str
    monthly_rent: NonNegWon
    has_car: bool
    marital_status: str | None = Field(default=None, description="미혼 / 기혼 (모르면 None)")
    household_size: int | None = Field(default=None, ge=1, le=10, description="가구원 수")
    household_income: NonNegWon | None = Field(
        default=None,
        description="가구 월 소득 (가구원 소득 합계). 1인 가구거나 모르면 None",
    )
    company_size: Literal["중소기업", "중견기업", "대기업", "공공기관"] | None = Field(
        default=None, description="다니는 회사 규모 (다니지 않거나 모르면 None)"
    )
    workplace_region: str | None = Field(
        default=None, description="회사 소재지 (예: 제주시, 서귀포시, 제주 외 지역). 모르면 None"
    )
    enrolled_savings: list[str] = Field(
        default_factory=list,
        description="이미 가입해 넣고 있는 정책 적금 이름 (예: 청년미래적금). 다시 추천하지 않는다",
    )


# 직접 입력 모드에서 '이미 가입 중'으로 고를 수 있는 정책 적금·청약
# (온통청년 정책 이름에 들어 있는 말)
EnrollableSaving = Literal[
    "청년미래적금", "청년도약계좌", "청년내일저축계좌", "청년주택드림청약통장"
]
ENROLLABLE_SAVINGS: tuple[str, ...] = (
    "청년미래적금",
    "청년도약계좌",
    "청년내일저축계좌",
    "청년주택드림청약통장",
)


class EnrolledSaving(Contract):
    """이미 가입해 매달 넣고 있는 정책 적금·청약."""

    name: EnrollableSaving
    monthly_amount: int = Field(ge=0, le=5_000_000, description="월 납입액(원). 모르면 0")
    start_month: date | None = Field(
        None, description="가입(첫 납입) 월의 1일. 목표에 포함할 때 쌓인 돈을 계산하는 데 쓴다"
    )
    include_in_goal: bool = Field(
        False, description="목표 금액에 포함 (목표 시점에 쌓여 있을 돈을 목표에서 뺀다)"
    )

    @model_validator(mode="after")
    def _start(self) -> Self:
        if self.include_in_goal and self.start_month is None:
            raise ValueError("목표에 포함하려면 가입 월(start_month)이 필요합니다")
        if self.start_month is not None and self.start_month > date.today():
            raise ValueError("가입 월은 이번 달까지만 넣을 수 있습니다")
        return self


class EnrolledInGoal(Contract):
    """목표에 포함한 가입 중 적금이 목표 시점에 얼마나 쌓여 있는지 (agents.enrolled 계산)."""

    name: str
    monthly_amount: NonNegWon
    start_month: date
    paid_months: int = Field(ge=0, description="목표 시점까지 낸 개월 수 (만기면 만기 개월)")
    matures_on: date | None = Field(description="만기 월 (청약통장처럼 만기가 없으면 None)")
    matured: bool = Field(description="목표 시점 전에 만기가 되는지")
    principal: NonNegWon
    interest: NonNegWon = Field(description="만기 이자 (만기 전이면 0)")
    contribution: NonNegWon = Field(description="정부 기여금 (만기 전이면 0)")
    amount: NonNegWon = Field(description="목표에 넣은 금액 = 원금 + 이자 + 기여금")
    note: str = Field(description="어떻게 계산했는지·주의할 점 (화면에 그대로)")

    @model_validator(mode="after")
    def _amount(self) -> Self:
        if self.amount != self.principal + self.interest + self.contribution:
            raise ValueError("amount 는 원금 + 이자 + 기여금이어야 합니다")
        return self


class SavingsGoal(Contract):
    description: str = Field(description="사용자가 말한 목표 (예: 1년 안에 비상금 1,000만 원)")
    target_amount: int = Field(gt=0)
    months: int = Field(ge=1, le=120)


class AdvisorRequest(Contract):
    """오케스트레이터 입력 (API 요청)."""

    user_id: str
    goal: SavingsGoal
    analysis_months: int = Field(default=3, ge=1, le=12, description="최근 몇 개월 거래를 분석할지")


# ---------------------------------------------------------------------------
# 1. 지출 분석
# ---------------------------------------------------------------------------


class SpendingInput(Contract):
    profile: UserProfile
    period_start: date
    period_end: date

    @model_validator(mode="after")
    def _period(self) -> Self:
        if self.period_start > self.period_end:
            raise ValueError("period_start 가 period_end 보다 늦습니다")
        return self


class LeakType(StrEnum):
    SUBSCRIPTION = "subscription"  # 겹치는 구독
    DELIVERY = "delivery"  # 배달 과다
    LATE_NIGHT = "late_night"  # 심야 편의점·쇼핑
    IMPULSE = "impulse"  # 충동구매 (온라인 쇼핑 등)
    SMALL_FREQUENT = "small_frequent"  # 잦은 소액 (카페 등)
    TRANSPORT = "transport"  # 교통비 (혜택으로 줄일 여지)
    OTHER = "other"


class Leak(Contract):
    """새는 돈 한 항목."""

    leak_type: LeakType
    title: str = Field(
        default="", description="화면에 보일 이름 (예: 심야 배달, 심야 온라인 쇼핑, 구독 4개)"
    )
    category: str = Field(description="거래 카테고리 (식비, 구독, 쇼핑 …)")
    subcategory: str | None = None
    monthly_amount: NonNegWon = Field(description="이 항목의 월 평균 지출")
    monthly_count: float = Field(ge=0, description="월 평균 건수")
    reducible_amount: NonNegWon = Field(description="현실적으로 줄일 수 있는 월 금액")
    reason: str = Field(description="새는 돈으로 본 근거 (사용자에게 보여줄 문장)")
    tip: str = Field(default="", description="줄이는 방법 (사용자에게 보여줄 문장)")
    evidence_tx_ids: list[str] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def _reducible(self) -> Self:
        if self.reducible_amount > self.monthly_amount:
            raise ValueError("reducible_amount 는 monthly_amount 를 넘을 수 없습니다")
        return self


class CategorySpending(Contract):
    category: str
    monthly_amount: NonNegWon
    share: float = Field(ge=0, le=1, description="월 지출 중 비중")


class SpendingSummary(Contract):
    """도구 get_monthly_spending 결과. 새는 돈을 붙이면 SpendingAnalysis 가 된다."""

    user_id: str
    period_start: date
    period_end: date
    months: int = Field(ge=1, description="평균을 낸 개월 수")
    monthly_income: NonNegWon
    monthly_spending: NonNegWon
    savings_capacity: Won
    categories: list[CategorySpending] = Field(description="월평균 지출이 큰 순")
    monthly_card_spending: NonNegWon = Field(
        default=0, description="신용·체크카드 월평균 사용액 (카드 실적 우대 판정용)"
    )
    auto_debit_count: int = Field(
        default=0, ge=0, description="자동이체로 나가는 정기 지출 건수 (공과금·통신비 등)"
    )

    @model_validator(mode="after")
    def _totals(self) -> Self:
        if self.savings_capacity != self.monthly_income - self.monthly_spending:
            raise ValueError("savings_capacity 는 monthly_income - monthly_spending 이어야 합니다")
        if sum(c.monthly_amount for c in self.categories) != self.monthly_spending:
            raise ValueError("카테고리 합계가 monthly_spending 과 다릅니다")
        return self


class LocalCurrencyItem(Contract):
    subcategory: str = Field(description="외식 / 커피 / 장보기")
    monthly_amount: NonNegWon


class SourceLink(Contract):
    title: str
    date: str = Field(description="발표·보도 날짜 (YYYY-MM-DD)")
    url: HttpUrl


class LocalCurrencySaving(Contract):
    """제주 지역화폐(탐나는전)로 결제하면 돌려받는 금액 (규칙 계산, agents.local_currency)."""

    name: str = Field(default="탐나는전")
    eligible_monthly_spending: NonNegWon = Field(description="적립 대상으로 본 월평균 지출")
    items: list[LocalCurrencyItem] = Field(description="대상 지출 세부 (큰 순)")
    reward_rate: float = Field(ge=0, le=1, description="포인트 적립률 (0.1 = 10%)")
    monthly_payment_cap: NonNegWon = Field(description="월 적립 대상 결제 한도")
    monthly_saving: NonNegWon = Field(description="월 적립액 = min(대상 지출, 한도) × 적립률")
    policy_note: str = Field(description="적용한 정책 (기간·한도)")
    source: str = Field(description="정책 출처")
    source_links: list[SourceLink] = Field(default_factory=list, description="정책 발표·보도 링크")
    included_merchants: list[str] = Field(default_factory=list, description="계산에 넣은 가맹점")
    excluded_merchants: list[str] = Field(
        default_factory=list, description="외식·카페·장보기지만 뺀 가맹점 (대형마트·프랜차이즈 등)"
    )
    estimated: bool = Field(
        default=False,
        description="거래 내역 없이 입력한 식비·카페 전부로 잡은 최대치인지 (배달·대형마트 포함)",
    )
    reduced_by_cuts: NonNegWon = Field(
        default=0,
        description="계획의 지출 줄이기(새는 돈 TOP 3)와 겹쳐 대상 지출에서 뺀 월 금액. "
        "줄이자고 한 카페 결제에서 또 적립받는다고 세지 않게 (tools.local_after_cuts)",
    )

    @model_validator(mode="after")
    def _saving(self) -> Self:
        base = min(self.eligible_monthly_spending, self.monthly_payment_cap)
        expected = int(base * self.reward_rate)
        if abs(self.monthly_saving - expected) > 1:
            raise ValueError("monthly_saving 은 min(대상 지출, 한도) × 적립률이어야 합니다")
        return self


class SpendingAnalysis(Contract):
    """지출 분석 결과: {월 수입, 월 지출, 저축 여력, 새는 돈 목록}."""

    user_id: str
    period_start: date
    period_end: date
    monthly_income: NonNegWon
    monthly_spending: NonNegWon
    savings_capacity: Won = Field(description="월 수입 - 월 지출 (음수면 적자)")
    category_breakdown: list[CategorySpending]
    monthly_card_spending: NonNegWon = Field(
        default=0, description="신용·체크카드 월평균 사용액 (카드 실적 우대 판정용)"
    )
    auto_debit_count: int = Field(
        default=0, ge=0, description="자동이체로 나가는 정기 지출 건수 (공과금·통신비 등)"
    )
    leaks: list[Leak] = Field(description="줄일 수 있는 금액이 큰 순. 앞의 3개가 TOP 3")
    local_currency: LocalCurrencySaving | None = Field(
        default=None, description="탐나는전 결제로 돌려받을 수 있는 금액 (제주)"
    )
    transactions_known: bool = Field(
        default=True,
        description="거래 내역으로 만든 분석인지 (False: 직접 입력, 카드 실적·자동이체 모름)",
    )
    capacity_assumption: str | None = Field(
        default=None,
        description="저축 여력을 계산하지 않고 가정했을 때 그 근거 (예: 월 소득의 절반). "
        "거래 내역·항목별 지출로 계산했으면 None",
    )
    summary: str = Field(default="", description="지출 분석 요약 (사용자에게 보여줄 문장)")
    ai_explained: bool = Field(
        default=False, description="설명 문장을 Gemini 가 썼는지 (False 면 템플릿 문장)"
    )

    @model_validator(mode="after")
    def _capacity(self) -> Self:
        if self.savings_capacity != self.monthly_income - self.monthly_spending:
            raise ValueError("savings_capacity 는 monthly_income - monthly_spending 이어야 합니다")
        return self

    @property
    def reducible_total(self) -> int:
        return sum(leak.reducible_amount for leak in self.leaks)

    @property
    def top_leaks(self) -> list[Leak]:
        return self.leaks[:TOP_LEAKS]

    @property
    def top_reducible_total(self) -> int:
        """새는 돈 TOP 3 를 줄이면 아낄 수 있는 월 금액."""
        return sum(leak.reducible_amount for leak in self.top_leaks)


# ---------------------------------------------------------------------------
# 직접 입력 모드의 지출 (거래 내역 파일 또는 항목별 월 지출)
# ---------------------------------------------------------------------------

MAX_STATEMENT_TRANSACTIONS = 3000
PaymentMethod = Literal["신용카드", "체크카드", "자동이체", "계좌이체"]
SpendingCategory = Literal[
    "주거",
    "식비",
    "카페",
    "교통",
    "통신",
    "구독",
    "쇼핑",
    "생활",
    "보험",
    "의료",
    "여가",
    "교육",
    "가족",
    "기타",
]


class StatementTx(Contract):
    """거래 내역 파일에서 읽은 지출 한 건. 입금은 Statement.incomes 로 따로 (월 수입 찾기)."""

    tx_id: str = Field(max_length=20)
    tx_at: datetime
    time_known: bool = Field(
        default=True, description="파일에 결제 시각이 있었는지 (없으면 심야 지출을 판정하지 않음)"
    )
    amount: int = Field(gt=0, le=100_000_000, description="지출 금액(원, 양수)")
    merchant: str = Field(max_length=80)
    category: str = Field(max_length=20)
    subcategory: str | None = Field(default=None, max_length=20)
    payment_method: PaymentMethod
    is_recurring: bool = Field(default=False, description="매달 나가는 정기 결제로 봤는지")


SetAsideReason = Literal["loan", "deposit", "account", "large"]


class SetAsideTx(Contract):
    """지출에서 기본으로 빼 둔 출금. 화면이 보여 주고 사용자가 지출에 넣을 수 있다."""

    tx: StatementTx
    reason: SetAsideReason = Field(
        description="loan: 대출 상환, deposit: 보증금·목돈, "
        "account: 계좌번호·은행으로 보낸 이체, large: 한 번에 나간 큰 출금"
    )


class SavingCandidate(Contract):
    """적금·저축일 수 있는 이체: 계좌로 보낸 딱 떨어지는 금액 (같은 곳·같은 금액끼리 묶음).

    지출에서는 이미 빼 두었다. 사용자가 적금이라고 고르면 화면이 monthly_amount 를
    '그 밖의 적금·저축'(other_savings_monthly)에 더한다.
    """

    key: str = Field(max_length=20, description="고를 때 쓰는 이름 (파일 안에서만 유일)")
    recipient: str = Field(max_length=80, description="받는 곳 (내역의 내용 그대로)")
    amount: int = Field(gt=0, le=100_000_000, description="한 번에 보낸 금액")
    count: int = Field(ge=1, description="기간 안에 보낸 횟수")
    last_at: date
    auto_debit: bool = Field(description="자동이체로 나갔는지")
    monthly_amount: NonNegWon = Field(description="월평균 (만 원 단위 버림)")


class StatementPreview(Contract):
    """지출 미리 보기 (월평균). 빼 둔 출금을 넣거나 뺄 때 다시 계산한다."""

    period_start: date
    period_end: date
    months: int = Field(ge=1, le=3)
    monthly_spending: NonNegWon
    categories: list[CategorySpending] = Field(description="카테고리별 월평균 (큰 순)")


class StatementPreviewRequest(Contract):
    transactions: list[StatementTx] = Field(min_length=1, max_length=MAX_STATEMENT_TRANSACTIONS)
    period_start: date | None = Field(None, description="Statement.period_start (파일 전체 기간)")
    period_end: date | None = Field(None, description="Statement.period_end")

    @property
    def bounds(self) -> tuple[date, date] | None:
        return statement_bounds(self.period_start, self.period_end)


def statement_bounds(start: date | None, end: date | None) -> tuple[date, date] | None:
    """올린 파일의 기간 (둘 다 있을 때만)."""
    return (start, end) if start and end else None


IncomeKind = Literal[
    "salary",
    "employer",
    "interest",
    "other",
    "refund",
    "person",
    "large",
    "pass_through",
    "account",
]
INCOME_INCLUDED: frozenset[str] = frozenset({"salary", "employer", "interest", "other"})


class IncomeTx(Contract):
    """통장 입금 한 건과 월 수입에 넣었는지 (은행 거래 내역일 때만)."""

    tx_at: datetime
    amount: int = Field(gt=0, le=1_000_000_000)
    payer: str = Field(max_length=80, description="입금한 곳 (내용 열)")
    kind: IncomeKind = Field(
        description="salary: 급여, employer: 급여를 준 곳의 다른 입금, interest: 이자·캐시백, "
        "other: 회사·기관 입금 (여기까지 월 수입에 넣는다) / refund: 카드 환불, "
        "person: 사람 이름 입금, large: 큰 목돈, pass_through: 받아서 바로 보낸 돈, "
        "account: 계좌번호뿐인 입금 (내 다른 계좌일 수 있다)"
    )
    included: bool


class Statement(Contract):
    """POST /api/statements 응답: 파일을 읽어 분류한 지출. 서버에 저장하지 않는다.

    화면은 이것을 보여 주고, 분석할 때 transactions 를 그대로 다시 보낸다.
    """

    files: list[str] = Field(description="읽은 파일 이름")
    period_start: date
    period_end: date
    months: int = Field(ge=1, le=3, description="월평균을 낼 개월 수 (기간으로 계산)")
    transactions: list[StatementTx] = Field(max_length=MAX_STATEMENT_TRANSACTIONS)
    time_known: bool = Field(description="결제 시각이 있는 내역인지 (없으면 심야 지출 판정 안 함)")
    skipped_count: int = Field(
        ge=0, description="지출에서 뺀 줄 (입금·취소·카드대금 결제·저축 이체·기간 밖)"
    )
    ai_classified_count: int = Field(ge=0, description="규칙에 없어 Gemini 가 분류한 가맹점 수")
    monthly_spending: NonNegWon = Field(description="월평균 지출 (미리 보기)")
    categories: list[CategorySpending] = Field(description="카테고리별 월평균 (미리 보기, 큰 순)")
    saving_transfers_monthly: NonNegWon = Field(
        default=0,
        description="적금·저축으로 보낸 이체 월평균 (정책 적금 제외, 만 원 단위 버림). "
        "화면이 '그 밖의 적금·저축'에 미리 채운다",
    )
    detected_savings: list[EnrollableSaving] = Field(
        default_factory=list, description="내역에 이름이 보인 정책 적금 (이미 가입 중일 수 있음)"
    )
    monthly_income: NonNegWon | None = Field(
        default=None,
        description="통장 입금에서 찾은 월평균 수입 (급여·회사·기관 입금·이자). 카드뿐이면 None",
    )
    incomes: list[IncomeTx] = Field(
        default_factory=list, max_length=300, description="입금과 월 수입에 넣었는지 (큰 순)"
    )
    set_aside: list[SetAsideTx] = Field(
        default_factory=list,
        max_length=200,
        description="대출 상환·보증금·큰 일회성 출금 (지출에서 뺌. 넣으려면 transactions 에)",
    )
    bank_included: bool = Field(
        default=False,
        description="통장 내역이 들어 있는지 (없으면 카드 내역뿐이라 계좌이체 고정비가 빠져 있다)",
    )
    saving_candidates: list[SavingCandidate] = Field(
        default_factory=list,
        max_length=20,
        description="적금·저축일 수 있는 이체 (지출에서 뺌, set_aside 와 겹치지 않음). "
        "사용자가 고르면 그 밖의 적금·저축에 더한다",
    )


FixedCostCategory = Literal["주거", "보험", "기타"]


class FixedCostInput(Contract):
    """카드 내역에 없는, 계좌이체로 나가는 고정비 (월세·관리비, 보험, 그 밖의 고정비)."""

    category: FixedCostCategory = Field(description="주거(월세·관리비) / 보험 / 기타(통신·학원 등)")
    monthly_amount: int = Field(ge=0, le=20_000_000)


class CategoryInput(Contract):
    """항목별로 직접 넣은 한 달 지출."""

    category: SpendingCategory
    monthly_amount: int = Field(ge=0, le=20_000_000)


# ---------------------------------------------------------------------------
# 2. 혜택 탐색
# ---------------------------------------------------------------------------


class BenefitType(StrEnum):
    CASH = "cash"  # 현금성 지원금
    TRANSPORT = "transport"  # 교통비 지원
    HOUSING = "housing"  # 월세·주거 지원
    ASSET_MATCHING = "asset_matching"  # 자산형성 매칭 (정부 기여금 등)
    LOAN = "loan"  # 대출·보증 (자격이 맞아도 금융기관 심사를 거쳐 결정)
    TAX = "tax"  # 세제 혜택
    OTHER = "other"


class Eligibility(StrEnum):
    ELIGIBLE = "eligible"  # 프로필로 조건 충족 확인
    NEEDS_CHECK = "needs_check"  # 소득 증빙 등 추가 확인 필요
    INELIGIBLE = "ineligible"


class PolicyRequirements(Contract):
    """정책 원문에서 뽑은 자격 조건 (사용자와 상관없이 정책마다 한 번, manage.py
    extract_policy_requirements → BigQuery policy_requirements).

    프로필로 판단할 수 있는 조건(혼인·주거·고용·지역·소득)은 구조화해 코드가 판정하고
    (agents.policy_rules), 프로필로 알 수 없는 조건만 other_conditions 에 남겨
    '확인 필요'로 보여 준다.
    """

    benefit_type: BenefitType
    monthly_value: int = Field(
        default=0, ge=0, description="원문에 적힌 월 지원 금액(원), 없으면 0"
    )
    related_categories: list[str] = Field(default_factory=list)
    conditions: list[str] = Field(default_factory=list, description="핵심 자격 조건 요약 2~4개")
    marital: Literal["any", "married_or_parent"] = Field(
        default="any", description="married_or_parent: 신혼부부·기혼·예비부부·자녀 양육 가구 대상"
    )
    living_apart: bool = Field(
        default=False, description="부모와 따로 사는 청년(독립 세대·세대주) 대상"
    )
    homeless: bool = Field(default=False, description="무주택자 대상")
    public_rental: Literal["any", "required", "excluded"] = Field(
        default="any",
        description="공공임대주택(행복주택 등) 입주자 대상(required) / 제외(excluded)",
    )
    employment: Literal["any", "employed", "regular", "unemployed", "student", "self_employed"] = (
        Field(default="any", description="고용 조건")
    )
    region: str | None = Field(
        default=None, description="제주 안 특정 시·읍·면 거주 조건 (예: 서귀포시). 없으면 null"
    )
    median_income_limit: int | None = Field(
        default=None, ge=1, le=500, description="본인 가구 기준 중위소득 N% 이하"
    )
    personal_income_limit: int | None = Field(
        default=None, ge=1, description="본인 연 소득(총급여) 상한(원)"
    )
    other_conditions: list[str] = Field(
        default_factory=list, description="프로필로 판단할 수 없는 조건 (확인 필요로 보여 줌)"
    )
    employer_conditions: list[str] = Field(
        default_factory=list,
        description="신청자가 아니라 회사·사업주가 갖추거나 해 줘야 하는 조건 (숙소 제공, "
        "주거지원비 지급, 회사의 사업 참여 등). 사용자 정보로 알 수 없어 늘 '확인 필요'",
    )
    exclusions: list[str] = Field(
        default_factory=list,
        description="참여 제한 대상 (연체자·중복 수혜 등). 해당하지 않는다고 보고 판정에 쓰지 않음",
    )


class PolicyDoc(Contract):
    """벡터 검색으로 찾은 청년정책 한 건 (BigQuery youth_policies)."""

    policy_id: str
    name: str
    scope: str = Field(description="jeju | national")
    category: str | None = None
    subcategory: str | None = None
    supervising_org: str | None = None
    min_age: int | None = None
    max_age: int | None = None
    income_condition: str | None = None
    description: str | None = None
    support: str | None = None
    extra_qualification: str | None = None
    excluded_target: str | None = None
    apply_period: str | None = None
    apply_url: str | None = None
    ref_url: str | None = Field(
        default=None, description="참고 사이트 (신청 URL 이 없을 때 링크로)"
    )
    biz_end: date | None = None
    updated_at: str | None = Field(default=None, description="온통청년 최종 수정 시각 원문")
    ingested_at: datetime | None = Field(default=None, description="우리가 수집한 시각")
    distance: float = Field(description="쿼리와의 코사인 거리 (작을수록 가깝다)")
    requirements: PolicyRequirements | None = Field(
        default=None, description="미리 구조화한 자격 조건 (없으면 판정 때 추출)"
    )


class BenefitInput(Contract):
    """지출 분석과 병렬로 돈다. 프로필만으로 자격을 매칭하고, 지출과의 연결은 플래너가 한다."""

    profile: UserProfile
    query: str | None = Field(
        default=None, description="추가 관심사 (예: 월세, 교통비). 없으면 프로필로만 검색"
    )


class Benefit(Contract):
    benefit_id: str
    name: str
    provider: str = Field(description="주관 기관 (예: 제주특별자치도)")
    benefit_type: BenefitType
    eligibility: Eligibility
    estimated_monthly_value: NonNegWon = Field(description="월 환산 혜택 금액 (추정)")
    related_categories: list[str] = Field(
        default_factory=list, description="줄여 주는 지출 카테고리 (예: 교통)"
    )
    conditions: list[str] = Field(description="신청 조건 요약")
    unmet_conditions: list[str] = Field(
        default_factory=list, description="충족 못 했거나 확인 필요한 조건"
    )
    apply_url: HttpUrl | None = Field(
        default=None, description="원본 데이터의 신청 URL (기관 메인 페이지일 때도 있다)"
    )
    detail_url: HttpUrl | None = Field(
        default=None, description="온통청년 정책 상세 페이지 (정책번호로 만든다, 늘 그 사업 공고)"
    )
    source_updated_at: date | None = Field(
        default=None, description="온통청년에서 이 정책을 마지막으로 고친 날 (없으면 None)"
    )
    source: str = Field(
        description="출처 문서와 기준일 (RAG 검색 결과, 가드레일이 원문 대조에 사용)"
    )
    application_note: str | None = Field(
        default=None,
        description="자격과 별개로 지금 신청할 수 없을 때의 안내 (모집 기간 아님 등)",
    )

    @model_validator(mode="after")
    def _eligibility(self) -> Self:
        if self.eligibility != Eligibility.ELIGIBLE and not self.unmet_conditions:
            raise ValueError("eligible 이 아니면 unmet_conditions 에 이유를 적어야 합니다")
        return self


class BenefitSearchResult(Contract):
    user_id: str
    benefits: list[Benefit] = Field(description="받을 수 있음 → 확인 필요 → 해당 없음 순")
    query: str = Field(default="", description="정책 검색에 쓴 쿼리")
    income_basis: str | None = Field(
        default=None,
        description="가구 소득 비율(중위소득 약 N%)을 구한 근거와 가정 한 줄 (모르면 None)",
    )
    ai_explained: bool = Field(default=False, description="자격 판정을 Gemini 가 했는지")
    collected_at: date | None = Field(
        default=None,
        description="정책 정보를 온통청년에서 수집한 날 (서울 기준, 예전 결과에는 없다)",
    )


# ---------------------------------------------------------------------------
# 3. 상품 비교
# ---------------------------------------------------------------------------


class ProductInput(Contract):
    profile: UserProfile
    goal: SavingsGoal
    spending: SpendingAnalysis


class SavingsOffer(Contract):
    """도구 search_savings 결과 한 줄 (적금 옵션 + 월 납입액 기준 만기 계산).

    예상 금리(우대 조건 충족 여부)는 아직 모른다.
    상품 비교 에이전트가 판단해 ProductCandidate 로 만든다.
    """

    fin_co_no: str
    product_code: str
    bank_name: str
    product_name: str
    save_term_months: int = Field(ge=1)
    reserve_type: str | None = None
    rate_type: str | None = None
    base_rate: Rate
    max_rate: Rate
    monthly_deposit: NonNegWon
    max_monthly_limit: NonNegWon | None = None
    join_member: str | None = Field(default=None, description="가입 대상 원문")
    special_condition: str | None = Field(default=None, description="우대 조건 원문 (spcl_cnd)")
    join_way: str | None = Field(
        default=None, description="가입 방법 원문 (영업점,인터넷,스마트폰…)"
    )
    after_tax_interest_at_base: NonNegWon = Field(description="기본 금리만 받을 때 만기 세후 이자")
    after_tax_interest_at_max: NonNegWon = Field(
        description="우대 조건을 모두 채울 때 만기 세후 이자"
    )
    disclosure_month: str | None = Field(
        default=None,
        pattern=r"^\d{6}$",
        description="금감원 공시월 (YYYYMM, 금리의 기준. 예전 결과에는 없다)",
    )


class ConditionType(StrEnum):
    """우대 조건 유형. 유형마다 사용자 데이터로 충족 여부를 판정한다 (agents.conditions)."""

    SALARY_TRANSFER = "salary_transfer"  # 급여 이체
    CARD_USAGE = "card_usage"  # 카드 사용 실적
    UTILITY_AUTO_DEBIT = "utility_auto_debit"  # 공과금·통신비 등 자동이체
    SAVINGS_AUTO_TRANSFER = "savings_auto_transfer"  # 적금 납입 자동이체
    MARKETING_CONSENT = "marketing_consent"  # 마케팅 동의
    NON_FACE_TO_FACE = "non_face_to_face"  # 비대면·앱 가입
    DEPOSIT_KEEPING = "deposit_keeping"  # 매월 납입·만기 유지·목표 달성
    AGE = "age"  # 연령 (청년 등)
    FIRST_CUSTOMER = "first_customer"  # 신규·첫 거래 고객
    BANK_PRODUCT = "bank_product"  # 다른 상품 보유 (청약·입출금 통장 등)
    EVENT = "event"  # 이벤트·기간 한정
    OTHER = "other"


class ExtractedCondition(Contract):
    """우대 조건 원문에서 뽑은 조건 하나 (Gemini 추출, saving_conditions 테이블의 한 원소)."""

    condition_type: ConditionType
    description: str = Field(description="조건 요약 (원문 기준)")
    rate_bonus: float | None = Field(default=None, ge=0, le=20, description="우대 금리(%p)")
    required_amount: int | None = Field(
        default=None, ge=0, description="필요 금액 기준(원): 월 급여 이체액, 월 카드 실적 등"
    )
    required_count: int | None = Field(
        default=None, ge=0, description="필요 건수 기준: 자동이체 건수 등"
    )
    min_age: int | None = Field(default=None, ge=0, le=100)
    max_age: int | None = Field(default=None, ge=0, le=100)
    exclusive_group: str | None = Field(
        default=None, description="중복 적용 불가 조건끼리 같은 이름 (그룹 안에서 하나만 인정)"
    )
    alternative_path: str | None = Field(
        default=None,
        description="신규고객/기존고객처럼 둘 중 하나만 택하는 경로 이름. 경로 안 조건은 더하고, "
        "경로끼리는 합이 큰 쪽 하나만 인정. 모든 경로 공통 조건은 null",
    )


class SavingConditions(Contract):
    """적금 상품 하나의 구조화된 가입·우대 조건 (BigQuery saving_conditions 한 행)."""

    fin_co_no: str
    product_code: str
    monthly_min: int | None = Field(default=None, ge=0, description="월 최소 납입액(원)")
    monthly_max: int | None = Field(default=None, ge=0, description="월 납입 한도(원)")
    terms_months: list[int] = Field(default_factory=list, description="가입 가능 기간(개월)")
    max_total_bonus: float | None = Field(
        default=None, ge=0, le=20, description="우대 금리 합계 상한(%p). 원문에 없으면 null"
    )
    conditions: list[ExtractedCondition] = Field(default_factory=list)


class PreferentialCondition(Contract):
    condition_type: ConditionType | None = None
    text: str = Field(description="우대 조건 원문 요약")
    rate_bonus: float | None = Field(default=None, ge=0, le=100, description="우대 금리(%p)")
    achievable: bool | None = Field(
        description="사용자 프로필·거래로 충족 가능 여부. None 은 판단 불가"
    )
    requires_switch: bool = Field(
        default=False,
        description="급여 계좌·카드·자동이체를 이 은행으로 옮겨야 충족 (화면: '옮기면 충족')",
    )
    note: str = ""


class ProductCandidate(Contract):
    fin_co_no: str
    product_code: str
    bank_name: str
    product_name: str
    save_term_months: int = Field(ge=1)
    reserve_type: str | None = Field(default=None, description="정액적립식 / 자유적립식")
    rate_type: str | None = Field(default=None, description="단리 / 복리")
    base_rate: Rate
    max_rate: Rate
    expected_rate: Rate = Field(description="충족 가능한 우대 조건만 반영한 예상 금리")
    monthly_deposit: NonNegWon
    max_monthly_limit: NonNegWon | None = None
    expected_after_tax_interest: NonNegWon = Field(description="만기 세후 이자 (일반과세 15.4%)")
    expected_maturity_amount: NonNegWon
    preferential_conditions: list[PreferentialCondition] = Field(default_factory=list)
    join_way: str | None = Field(default=None, description="가입 방법 원문")
    online_signup: bool | None = Field(
        default=None, description="인터넷·스마트폰으로 가입할 수 있는지 (모르면 None)"
    )
    disclosure_month: str | None = Field(
        default=None,
        pattern=r"^\d{6}$",
        description="금감원 공시월 (YYYYMM, 금리의 기준. 예전 결과에는 없다)",
    )
    bank_kind: Literal["jeju", "regional", "internet", "national"] = Field(
        default="national", description="제주 지역은행 / 다른 지방은행 / 인터넷은행 / 시중은행"
    )

    @model_validator(mode="after")
    def _rates(self) -> Self:
        if not self.base_rate <= self.expected_rate <= self.max_rate:
            raise ValueError("base_rate ≤ expected_rate ≤ max_rate 를 만족해야 합니다")
        if self.max_monthly_limit is not None and self.monthly_deposit > self.max_monthly_limit:
            raise ValueError("monthly_deposit 이 상품 월 한도를 넘습니다")
        principal = self.monthly_deposit * self.save_term_months
        if self.expected_maturity_amount != principal + self.expected_after_tax_interest:
            raise ValueError("expected_maturity_amount 는 원금 + 세후 이자여야 합니다")
        return self


class DepositBasis(Contract):
    """월 납입액을 어떻게 정했는지 (화면에 근거로 보여 줌)."""

    capacity_label: str = Field(description="저축 여력 / 월 소득의 절반(직접 입력 가정)")
    savings_capacity: Won
    reducible: NonNegWon = Field(description="새는 돈 TOP 3 를 줄이면 아끼는 월 금액")
    possible: NonNegWon = Field(description="max(0, 저축 여력) + 새는 돈 절감액")
    needed: NonNegWon = Field(description="목표 금액 ÷ 기간 (만 원 단위 올림)")
    deposit: NonNegWon = Field(description="min(possible, needed) 의 만 원 단위 버림")
    limited_by: Literal["goal", "capacity"] = Field(
        description="goal: 목표에 필요한 만큼, capacity: 모을 수 있는 만큼"
    )

    @model_validator(mode="after")
    def _deposit(self) -> Self:
        if self.possible != max(0, self.savings_capacity) + self.reducible:
            raise ValueError("possible 은 max(0, 저축 여력) + 새는 돈 절감액이어야 합니다")
        if self.deposit != min(self.possible, self.needed) // 10_000 * 10_000:
            raise ValueError("deposit 은 min(possible, needed) 의 만 원 단위 버림이어야 합니다")
        return self


class PolicySavingsOption(Contract):
    """정부 기여금이 붙는 청년 적금(청년미래적금)과 추천 일반 적금을 같은 조건으로 비교.

    정책 적금은 만기가 정해져 있어(36개월) 일반 적금도 같은 월 납입액·기간으로 다시 계산한다.
    숫자는 모두 코드 계산값 (agents.policy_savings).
    """

    benefit_id: str = Field(description="혜택 판정 결과의 benefit_id (온통청년 정책 ID)")
    name: str
    monthly_deposit: NonNegWon = Field(description="비교 월 납입액 (정책 적금 월 한도 이내)")
    monthly_limit: NonNegWon = Field(description="정책 적금 월 납입 한도")
    term_months: int = Field(ge=1, description="정책 적금 만기 (개월)")
    base_rate: Rate = Field(description="정책 적금 기본 금리 (은행별 우대 금리 제외)")
    contribution_rate: float = Field(
        ge=0,
        description="계산에 쓴 정부 기여금 비율 (%, 납입액 대비. 우대형이면 우대형 비율, "
        "기여금 대상 소득을 넘으면 0)",
    )
    preferred_applied: bool = Field(
        default=False, description="회사 규모(중소기업)를 알아 우대형 기여금으로 계산했는지"
    )
    preferred_contribution_rate: float | None = Field(
        default=None, description="우대형 기여금 비율 (%, 중소기업 재직 등)"
    )
    interest: NonNegWon = Field(description="만기 이자 (비과세)")
    government_contribution: NonNegWon = Field(description="만기까지 받는 정부 기여금")
    maturity_amount: NonNegWon = Field(description="원금 + 비과세 이자 + 정부 기여금")
    compare_product_code: str = Field(description="같은 조건으로 비교한 일반 적금 (추천 상품)")
    compare_bank_name: str
    compare_product_name: str
    compare_rate: Rate = Field(description="일반 적금 예상 금리 (같은 금리가 이어진다고 가정)")
    compare_after_tax_interest: NonNegWon = Field(description="일반 적금 세후 이자 (15.4%)")
    compare_maturity_amount: NonNegWon
    extra_amount: Won = Field(description="정책 적금 수령액 − 일반 적금 수령액")
    open_now: bool = Field(description="지금 신청 기간인지")
    application_note: str | None = Field(default=None, description="신청 기간이 아닐 때 안내")
    notes: list[str] = Field(default_factory=list, description="비교 전제·유의 사항")
    source_url: HttpUrl | None = None
    preferred_extra_contribution: NonNegWon | None = Field(
        default=None,
        description="회사가 중소기업이면(우대형) 더 받는 기여금. 이미 우대형으로 계산했거나 "
        "우대형이 될 수 없어 보이면 None",
    )
    preferred_note: str | None = Field(default=None, description="우대형 조건 안내")
    contribution_condition: str | None = Field(
        default=None,
        description="기여금이 조건부일 때 그 조건 (세후 소득으로는 총급여 6,000만 원 이하인지 "
        "알 수 없을 때). 확실하면 None",
    )

    @model_validator(mode="after")
    def _amounts(self) -> Self:
        principal = self.monthly_deposit * self.term_months
        if self.monthly_deposit > self.monthly_limit:
            raise ValueError("monthly_deposit 이 정책 적금 월 한도를 넘습니다")
        if self.maturity_amount != principal + self.interest + self.government_contribution:
            raise ValueError("maturity_amount 는 원금 + 이자 + 정부 기여금이어야 합니다")
        if self.compare_maturity_amount != principal + self.compare_after_tax_interest:
            raise ValueError("compare_maturity_amount 는 원금 + 세후 이자여야 합니다")
        if self.extra_amount != self.maturity_amount - self.compare_maturity_amount:
            raise ValueError("extra_amount 는 두 수령액의 차이여야 합니다")
        return self


class ProductComparison(Contract):
    monthly_deposit: NonNegWon = Field(description="비교 기준 월 납입액")
    term_months: int = Field(ge=1)
    candidates: list[ProductCandidate] = Field(max_length=5)
    recommended_product_code: str | None = None
    recommendation_reason: str = Field(default="", description="추천 이유 (사용자에게 보여줄 문장)")
    deposit_basis: DepositBasis | None = Field(default=None, description="월 납입액 근거")
    policy_option: PolicySavingsOption | None = Field(
        default=None,
        description="자격이 되는 정부 기여금 적금과 추천 적금의 같은 조건 비교 (없으면 None)",
    )
    ai_explained: bool = Field(
        default=False, description="우대 조건 판정·추천 이유를 Gemini 가 했는지"
    )

    @model_validator(mode="after")
    def _recommended(self) -> Self:
        codes = {c.product_code for c in self.candidates}
        if self.recommended_product_code is not None and self.recommended_product_code not in codes:
            raise ValueError("recommended_product_code 가 후보에 없습니다")
        return self


# ---------------------------------------------------------------------------
# 4. 플래너
# ---------------------------------------------------------------------------


class Severity(StrEnum):
    ERROR = "error"  # 고치기 전에는 사용자에게 내보낼 수 없음
    WARNING = "warning"  # 내보내되 기록


class GuardrailIssue(Contract):
    rule_id: str = Field(description="위반한 규칙 ID (예: NUM_CAPACITY)")
    severity: Severity
    path: str = Field(description="문제 위치 (예: plan.actions[2].monthly_impact)")
    message: str
    before: str | None = Field(
        default=None, description="고친 문제(fixed)일 때 고치기 전 문장 (문장 위치일 때만)"
    )
    after: str | None = Field(default=None, description="고친 문제(fixed)일 때 고친 뒤 문장")


class AmountMatch(Contract):
    """가드레일이 문장 속 금액을 어느 계산값과 맞춰 봤는지 (점검 기록에 펼쳐 보여 준다)."""

    amount: str = Field(description="문장에 쓰인 금액 그대로 (예: 59만 원)")
    source: str = Field(description="맞춰 본 계산값 (예: 적금 비교 · 월 납입액)")
    path: str = Field(description="금액이 나온 문장 위치")


DecisionId = Literal[
    "spending_source", "local_currency", "loan", "policy_saving", "deposit", "revision", "fallback"
]


class Decision(Contract):
    """오케스트레이터가 이번 결과에서 내린 판단 하나 (agents.decisions, 결과 값으로 만든다).

    순서는 고정이지만 무엇을 켜고 끌지는 앞 단계 결과를 보고 정한다는 기록.
    """

    decision_id: DecisionId
    agent: Literal["data", "spending", "benefits", "products", "planner", "guardrail"] | None = (
        Field(description="판단에 따라 일이 달라진 에이전트 (None: 흐름 전체)")
    )
    condition: str = Field(description="본 것 (예: 목표가 전세 보증금이고 대출보증 자격이 맞음)")
    action: str = Field(description="그래서 한 일 (예: 대출 시나리오를 켬)")
    taken: bool = Field(description="갈래를 켰는지 (False 면 건너뛴 갈래)")


QuestionId = Literal["why_product", "why_amount", "leaks", "policy_saving", "benefits", "check"]


class PlanQuestion(Contract):
    """결과 화면의 질문 칩 하나와 답 (agents.questions).

    자유 대화 대신 정해진 질문만 둔다. 답은 계획 결과의 값으로만 조립하고(LLM 없음),
    가드레일 문장 규칙과 '계산값에 없는 금액' 검사를 통과한 것만 싣는다.
    """

    question_id: QuestionId
    question: str
    answer: list[str] = Field(min_length=1, max_length=6, description="답 문장 (한 줄씩)")
    basis: str = Field(description="답에 쓴 결과 (예: 적금 비교 · 월 납입액 근거)")


class Handoff(Contract):
    """에이전트 사이에 주고받은 데이터 한 줄 (결과에서 만든다, 숫자는 계산값)."""

    source: Literal["data", "spending", "benefits", "products", "planner", "guardrail"]
    target: Literal["spending", "benefits", "products", "planner", "guardrail", "response"]
    label: str = Field(description="무엇을 넘겼는지 (예: 저축 여력·줄일 돈)")
    detail: str = Field(
        description="넘긴 값 (예: 저축 여력 32만 원 + 줄일 돈 27만 원 → 월 59만 원)"
    )
    fallback: bool = Field(default=False, description="보낸 쪽이 대체 결과를 썼는지")


class TextCheckRequest(Contract):
    """가드레일 체험: 사용자가 넣은 문장을 문장 규칙으로 검사한다 (LLM 없음)."""

    text: str = Field(min_length=1, max_length=300)


class TextRuleResult(Contract):
    rule_id: str
    label: str
    passed: bool
    found: str | None = Field(default=None, description="걸린 표현")


class TextCheckResult(Contract):
    passed: bool
    rules: list[TextRuleResult]


class HousingLoanOption(Contract):
    """보증금 목표를 계획만으로 못 이룰 때 전월세 대출보증을 쓰는 시나리오.

    보증금의 loan_ratio 를 대출로 마련하고 나머지(own_amount)만 직접 모은다. 이 시나리오가 있으면
    계획(SavingsPlan.goal)과 적금 비교는 '직접 모을 돈'을 목표로 다시 만든다.
    숫자는 코드 계산값 (planner.housing_loan_goal). 대출 비율은 보수적 가정이다.
    """

    benefit_id: str = Field(description="자격이 확인된 대출·보증 혜택")
    name: str
    house_goal: SavingsGoal = Field(description="원래 목표 (전세 보증금 전체)")
    loan_ratio: float = Field(gt=0, lt=100, description="계산에 쓴 대출 비율 (%, 보증금 대비)")
    loan_amount: NonNegWon = Field(description="대출로 마련하는 금액 (만 원 단위 버림)")
    own_amount: NonNegWon = Field(description="직접 모아야 할 금액 = 보증금 − 대출")
    months_to_own: int = Field(ge=1, description="직접 모을 돈을 모으는 기간 (적금 기간)")
    months_without_loan: int | None = Field(
        default=None, ge=1, description="대출 없이 적금만으로 보증금 전체까지 걸리는 개월"
    )
    current_pace_without_loan: int | None = Field(
        default=None, ge=1, description="대출·적금 없이 지금 속도로 보증금 전체까지 걸리는 개월"
    )
    notes: list[str] = Field(default_factory=list, description="가정·유의 사항")

    @model_validator(mode="after")
    def _amounts(self) -> Self:
        if self.loan_amount + self.own_amount != self.house_goal.target_amount:
            raise ValueError("loan_amount + own_amount 는 보증금 목표와 같아야 합니다")
        if self.months_to_own > self.house_goal.months:
            raise ValueError("months_to_own 은 원래 목표 기간 안이어야 합니다")
        return self


class PlannerInput(Contract):
    profile: UserProfile
    goal: SavingsGoal
    spending: SpendingAnalysis
    benefits: BenefitSearchResult
    products: ProductComparison
    revision_feedback: list[GuardrailIssue] = Field(
        default_factory=list, description="가드레일이 돌려보낸 수정 요청 (재작성 시에만)"
    )
    housing_loan: HousingLoanOption | None = Field(
        default=None,
        description="대출보증 시나리오 (있으면 goal·products 는 이미 '직접 모을 돈' 기준)",
    )


class ActionType(StrEnum):
    CUT_SPENDING = "cut_spending"  # 새는 돈 줄이기
    APPLY_BENEFIT = "apply_benefit"  # 혜택 신청
    OPEN_PRODUCT = "open_product"  # 적금 가입
    USE_LOCAL_CURRENCY = "use_local_currency"  # 탐나는전으로 결제


class PlanAction(Contract):
    order: int = Field(ge=1, description="실행 순서")
    action_type: ActionType
    title: str
    detail: str
    monthly_impact: NonNegWon = Field(description="월 절감액·혜택액·납입액")
    ref_id: str | None = Field(
        default=None, description="근거 ID: leak_type / benefit_id / product_code"
    )
    conditional: bool = Field(
        default=False,
        description="자격 확인 전이라 확정되지 않은 금액 (needs_check 혜택). 화면에 '자격 충족 시'",
    )
    basis: str = Field(
        default="",
        description="금액이 어디서 나왔는지 (코드가 앞 단계 결과로 만든 한 줄. "
        "예: '심야 배달 월평균 33만 5,000원(월 14회) 중 16만 7,000원, 약 50%')",
    )


# 실천하면 매달 '더 생기는' 돈으로 세는 할 일 (적금 행동의 금액은 납입액이라 뺀다)
GAIN_ACTIONS = {"cut_spending", "use_local_currency", "apply_benefit"}


def monthly_gain(actions: list[PlanAction]) -> int:
    """할 일을 실천하면 매달 더 생기는 돈 (자격 확인 전 혜택은 확정이 아니라 뺀다)."""
    return sum(
        a.monthly_impact
        for a in actions
        if a.action_type.value in GAIN_ACTIONS and not a.conditional
    )


class WhatIfLoan(Contract):
    """'만약에'의 대출 비율 슬라이더 범위 (대출보증 시나리오가 있을 때만)."""

    ratio: float = Field(gt=0, lt=100, description="계획에 쓴 대출 비율 (%)")
    min_ratio: float = Field(gt=0, lt=100)
    max_ratio: float = Field(gt=0, lt=100)


class WhatIfBase(Contract):
    """'만약에' 시뮬레이터의 계산 재료 (계획을 만들 때 같이 만든다, 숫자는 모두 백엔드 값).

    슬라이더를 움직이면 이 재료와 슬라이더 값을 POST /api/what-if 로 보내 개월을 다시 계산한다.
    """

    goal_amount: NonNegWon = Field(description="목표 금액 (대출 시나리오면 보증금 전체)")
    deadline_months: int = Field(
        ge=1, le=120, description="목표 기간 (대출 시나리오면 보증금 목표 기간)"
    )
    savings_capacity: Won = Field(description="지금 매달 남는 돈 (지출 분석의 저축 여력)")
    leak_total: NonNegWon = Field(description="새는 돈 TOP 3 의 월 지출 합")
    planned_cut: NonNegWon = Field(
        description="계획이 줄이자고 한 월 금액 (TOP 3 의 줄일 수 있는 돈 합)"
    )
    planned_cut_percent: int = Field(
        ge=0, le=100, description="planned_cut / leak_total (반올림 %)"
    )
    planned_deposit: NonNegWon = Field(description="계획의 매달 적금액")
    planned_max_deposit: NonNegWon = Field(
        description="계획대로 줄일 때 매달 넣을 수 있는 최대 금액 (저축 여력 + 줄일 돈, 만 원 단위)"
    )
    rate: Rate = Field(description="추천 적금의 예상 금리 (없으면 0)")
    rate_type: str | None = None
    term_months: int | None = Field(default=None, ge=1, description="추천 적금 기간")
    monthly_limit: NonNegWon | None = Field(default=None, description="추천 적금 월 한도")
    loan: WhatIfLoan | None = None

    @model_validator(mode="after")
    def _sane(self) -> Self:
        if self.goal_amount > 10_000_000_000 or self.leak_total > 100_000_000:
            raise ValueError("금액이 너무 큽니다")
        if self.planned_cut > self.leak_total:
            raise ValueError("planned_cut 은 leak_total 을 넘을 수 없습니다")
        return self


class WhatIfRequest(Contract):
    """슬라이더 값. cut_percent None 은 계획 그대로. monthly_deposit None 은 자동:
    계획 적금액 + 계획보다 더 줄인 돈 (넣을 수 있는 최대까지)."""

    base: WhatIfBase
    cut_percent: int | None = Field(
        default=None, ge=0, le=100, description="새는 돈 TOP 3 를 줄이는 비율 (%)"
    )
    monthly_deposit: NonNegWon | None = Field(
        default=None,
        le=100_000_000,
        description="매달 적금액 (최대보다 크면 최대로). None 이면 계획 적금액 + 더 줄인 돈",
    )
    loan_ratio: float | None = Field(default=None, description="대출 비율 (%)")

    @model_validator(mode="after")
    def _loan(self) -> Self:
        loan = self.base.loan
        if self.loan_ratio is not None:
            if loan is None:
                raise ValueError("대출보증 시나리오가 없어 대출 비율을 바꿀 수 없습니다")
            if not loan.min_ratio <= self.loan_ratio <= loan.max_ratio:
                raise ValueError(
                    f"대출 비율은 {loan.min_ratio:g}~{loan.max_ratio:g}% 안이어야 합니다"
                )
        return self


class WhatIfResult(Contract):
    """POST /api/what-if 응답: 슬라이더 값으로 다시 계산한 목표까지 걸리는 기간."""

    cut_percent: int = Field(ge=0, le=100)
    cut_amount: NonNegWon = Field(description="새는 돈에서 매달 줄이는 돈")
    max_deposit: NonNegWon = Field(
        description="매달 넣을 수 있는 최대 금액 (저축 여력 + 줄인 돈, 만 원 단위)"
    )
    monthly_deposit: NonNegWon = Field(description="계산에 쓴 매달 적금액")
    loan_ratio: float | None = None
    loan_amount: NonNegWon = Field(
        default=0, description="대출로 마련하는 돈 (시나리오가 없으면 0)"
    )
    target_amount: NonNegWon = Field(description="직접 모을 돈 (목표 금액 − 대출)")
    months: int | None = Field(description="목표까지 걸리는 개월. 10년 안에 못 닿으면 None")
    deadline_months: int = Field(ge=1)
    within: bool = Field(description="목표 기간 안에 닿는지")
    projected_amount: NonNegWon = Field(description="목표 기간 끝에 모인 돈 (세후 이자 포함)")


class CalendarEvent(Contract):
    """할 일 → 캘린더 일정 (구글 캘린더 추가 링크·.ics). 하루 종일 일정, 날짜는 백엔드가 정한다."""

    action_order: int | None = Field(
        default=None, description="연결된 할 일 순서 (없으면 여러 할 일 묶음)"
    )
    title: str
    description: str
    date: date
    repeat_months: int | None = Field(
        default=None, ge=2, le=60, description="매달 같은 날 반복하는 횟수 (적금 넣는 날)"
    )


class SavingsPlan(Contract):
    user_id: str
    goal: SavingsGoal
    monthly_saving_target: NonNegWon
    actions: list[PlanAction] = Field(min_length=1)
    projected_amount: NonNegWon = Field(description="목표 기간 끝 예상 모은 돈 (세후 이자 포함)")
    achieves_goal: bool
    months_to_goal: int | None = Field(
        default=None, ge=1, description="이 계획으로 목표까지 걸리는 개월"
    )
    current_monthly_saving: Won = Field(
        default=0, description="지금 속도: 계획 없이 매달 남는 돈 (지출 분석의 저축 여력)"
    )
    monthly_gain: NonNegWon = Field(
        default=0,
        description=(
            "이번 달 할 일을 실천하면 매달 아끼거나 돌려받는 돈: "
            "지출 줄이기·확정된 혜택(아끼는 돈) + 탐나는전 포인트(돌려받는 돈, 현금 저축 아님). "
            "적금 납입액·자격 확인 전 혜택은 빼고"
        ),
    )
    current_pace_months: int | None = Field(
        default=None,
        ge=1,
        description=(
            "지금 속도(저축 여력만, 이자 없이)로 목표까지 걸리는 개월. 못 닿으면(10년 넘게) None"
        ),
    )
    summary: str = Field(description="사용자에게 보여줄 3~5문장 요약")
    ai_explained: bool = Field(
        default=False, description="행동 문장·요약을 Gemini 가 썼는지 (False 면 템플릿 문장)"
    )
    loan_option: HousingLoanOption | None = Field(
        default=None,
        description="대출보증 시나리오 (있으면 이 계획의 goal 은 '직접 모을 돈')",
    )
    what_if: WhatIfBase | None = Field(
        default=None, description="'만약에' 시뮬레이터 계산 재료 (예전 저장 결과에는 없다)"
    )
    calendar: list[CalendarEvent] = Field(
        default_factory=list, description="할 일을 캘린더에 넣을 일정 (날짜는 만든 날 기준)"
    )

    @model_validator(mode="before")
    @classmethod
    def _fill_gain(cls, data: Any) -> Any:
        """monthly_gain 을 주지 않으면 할 일에서 채운다 (예전 저장 결과·스냅샷도 같은 값)."""
        if isinstance(data, dict) and "monthly_gain" not in data and "actions" in data:
            actions = [
                a if isinstance(a, PlanAction) else PlanAction.model_validate(a)
                for a in data["actions"]
            ]
            data = {**data, "monthly_gain": monthly_gain(actions)}
        return data

    @model_validator(mode="after")
    def _goal(self) -> Self:
        if self.achieves_goal != (self.projected_amount >= self.goal.target_amount):
            raise ValueError(
                "achieves_goal 이 projected_amount 와 target_amount 비교 결과와 다릅니다"
            )
        orders = [a.order for a in self.actions]
        if sorted(orders) != list(range(1, len(orders) + 1)):
            raise ValueError("actions.order 는 1부터 빠짐없이 이어져야 합니다")
        return self


# ---------------------------------------------------------------------------
# 5. 가드레일
# ---------------------------------------------------------------------------


class GuardrailInput(Contract):
    planner_input: PlannerInput
    plan: SavingsPlan


class Verdict(StrEnum):
    PASS = "pass"  # 그대로 내보냄
    REVISE = "revise"  # 플래너로 되돌려 재작성 (최대 1회)
    BLOCK = "block"  # 내보내지 않고 안전한 대체 응답


class CheckStatus(StrEnum):
    PASS = "pass"
    WARNING = "warning"
    ERROR = "error"
    SKIPPED = "skipped"  # Gemini 문장 검사를 못 함 (실패·시간 초과)


class GuardrailCheck(Contract):
    """가드레일 규칙 하나의 검사 기록 (화면의 '가드레일 점검 기록')."""

    rule_id: str
    group: Literal["표현", "숫자", "근거·자격", "개인정보"]
    label: str = Field(description="무엇을 확인했는지 (사용자에게 보여 줄 짧은 문장)")
    checked: int = Field(ge=0, description="검사한 대상 수 (문장·금액·행동)")
    unit: str = Field(description="checked 의 단위 (문장, 개, 건)")
    status: CheckStatus


class GuardrailResult(Contract):
    verdict: Verdict
    issues: list[GuardrailIssue] = Field(default_factory=list)
    disclaimers: list[str] = Field(default_factory=list, description="응답 끝에 붙일 고지 문구")
    checks: list[GuardrailCheck] = Field(
        default_factory=list, description="규칙별 검사 기록 (모든 규칙, 통과한 것 포함)"
    )
    amounts: list[AmountMatch] = Field(
        default_factory=list,
        description="문장 속 금액과 맞춰 본 계산값 (처음 나온 금액마다 하나, 화면 펼치기용)",
    )
    fixed: list[GuardrailIssue] = Field(
        default_factory=list,
        description="처음 검사에서 나와 고친 뒤 다시 검사해 해결된 문제 (재작성 과정)",
    )

    @model_validator(mode="after")
    def _verdict(self) -> Self:
        has_error = any(i.severity == Severity.ERROR for i in self.issues)
        if self.verdict == Verdict.PASS and has_error:
            raise ValueError("error 수준 이슈가 있으면 pass 할 수 없습니다")
        if self.verdict != Verdict.PASS and not has_error:
            raise ValueError("revise/block 은 error 수준 이슈가 하나 이상 필요합니다")
        return self


# ---------------------------------------------------------------------------
# 최종 응답
# ---------------------------------------------------------------------------


class AdvisorResponse(Contract):
    """가드레일을 통과한 결과만 사용자에게 나간다."""

    request: AdvisorRequest
    spending: SpendingAnalysis
    benefits: BenefitSearchResult
    products: ProductComparison
    plan: SavingsPlan
    guardrail: GuardrailResult
    revisions: int = Field(
        default=0, ge=0, le=1, description="가드레일 요청으로 플래너를 다시 돌린 횟수"
    )

    @model_validator(mode="after")
    def _passed(self) -> Self:
        if self.guardrail.verdict != Verdict.PASS:
            raise ValueError("가드레일을 통과하지 못한 계획은 응답으로 만들 수 없습니다")
        return self
