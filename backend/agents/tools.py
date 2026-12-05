"""에이전트가 호출하는 도구 함수 (BigQuery 조회 + 결정적 규칙).

- 금액·건수는 여기서 계산해 계약(Pydantic)으로 돌려준다. LLM 은 이 결과를 해석만 한다.
- 거래 분석 기간은 사용자의 마지막 거래 달을 포함한 최근 N개월(달력 기준)이다.
- 쿼리 결과를 계약으로 바꾸는 로직은 순수 함수로 분리해 BigQuery 없이 테스트한다.
"""

import logging
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from datetime import date
from decimal import Decimal
from typing import Any

from google.api_core.exceptions import NotFound

from agents import local_currency
from agents.calculator import after_tax, savings_interest
from agents.embeddings import embed
from agents.narration import won
from agents.schemas import (
    CategorySpending,
    Leak,
    LeakType,
    LocalCurrencyItem,
    LocalCurrencySaving,
    PolicyDoc,
    PolicyRequirements,
    SavingConditions,
    SavingsGoal,
    SavingsOffer,
    SourceLink,
    SpendingSummary,
    UserProfile,
)
from core.bigquery import query, table_id
from savings.services import list_savings_by_term

logger = logging.getLogger(__name__)

DEFAULT_MONTHS = 3
CONDITIONS_TABLE = "saving_conditions"
CARD_METHODS = frozenset({"신용카드", "체크카드"})

# 새는 돈 규칙 기준값
LATE_NIGHT_HOURS = frozenset({21, 22, 23, 0, 1, 2})  # 밤 9시 ~ 새벽 3시
LATE_NIGHT_MIN_MONTHLY_COUNT = 2  # 심야 배달·쇼핑이 월 2회 이상이면 후보
SMALL_AMOUNT = 10_000  # 소액 결제 기준 (원 이하)
SMALL_MIN_MONTHLY_COUNT = 8  # 소액 결제가 월 8회 이상이면 후보
# 구독이 이만큼 이상이면 겹치지 않아도 '구독 정리' 패턴으로 본다
SUBSCRIPTION_MANY = 3
# 제주-육지 왕복 항공권 (제주에 사는 육지 출신 청년의 고정 지출)
FLIGHT_SUBCATEGORY = "항공권"
FLIGHT_MIN_MONTHLY_COUNT = 0.5  # 두 달에 한 번 이상
FLIGHT_REDUCIBLE_RATIO = 0.1  # 도민 할인·특가 예약으로 아낄 수 있는 몫 (보수적 추정)
FLIGHT_TIP = "항공사 제주도민 할인(주민등록이 제주일 때)이나 특가 알림으로 미리 예약해 보세요."
SUBSCRIPTION_TIP = "겹치는 구독은 하나만 남기고, 지난달 거의 안 쓴 구독은 해지해 보세요."
SMALL_TITLES = {"커피": "카페"}
SMALL_CATEGORIES = frozenset({"카페", "식비", "생활"})  # 교통(버스비) 등 필수 지출은 제외
REDUCIBLE_RATIO = {  # 줄일 수 있는 금액 초기 추정 (LLM 이 monthly_amount 안에서 조정)
    LeakType.DELIVERY: 0.5,
    LeakType.LATE_NIGHT: 0.5,
    LeakType.SMALL_FREQUENT: 0.3,
}
MAX_EVIDENCE = 20

# 사용자 마지막 거래 달을 포함한 최근 @months 개월
_PERIOD_CTE = """
    period AS (
        SELECT
            DATE_SUB(DATE_TRUNC(MAX(tx_date), MONTH), INTERVAL (@months - 1) MONTH) AS start_date,
            LAST_DAY(MAX(tx_date)) AS end_date
        FROM `{transactions}`
        WHERE user_id = @user_id
    )
"""


# ---------------------------------------------------------------------------
# get_user_profile
# ---------------------------------------------------------------------------


def get_user_profile(user_id: str) -> UserProfile:
    """사용자 프로필(나이, 거주지, 고용형태, 월 실수령액, 월세, 차량 등)을 조회한다."""
    rows = query(
        f"""
        SELECT user_id, nickname, age, region, job, employment_type,
               monthly_net_income, pay_day, housing_type, monthly_rent, has_car,
               marital_status, household_size, household_income, company_size, workplace_region
        FROM `{table_id("synthetic_users")}`
        WHERE user_id = @user_id
        LIMIT 1
        """,
        {"user_id": user_id},
    )
    if not rows:
        raise LookupError(f"사용자를 찾을 수 없습니다: {user_id}")
    return UserProfile(**rows[0])


def get_savings_goal(user_id: str) -> SavingsGoal:
    """사용자가 정해 둔 저축 목표(설명, 목표 금액, 기간)를 조회한다."""
    rows = query(
        f"""
        SELECT savings_goal AS description, goal_amount AS target_amount, goal_months AS months
        FROM `{table_id("synthetic_users")}`
        WHERE user_id = @user_id
        LIMIT 1
        """,
        {"user_id": user_id},
    )
    if not rows:
        raise LookupError(f"사용자를 찾을 수 없습니다: {user_id}")
    return SavingsGoal(**rows[0])


# ---------------------------------------------------------------------------
# get_monthly_spending
# ---------------------------------------------------------------------------


def get_monthly_spending(user_id: str, months: int = DEFAULT_MONTHS) -> SpendingSummary:
    """최근 months 개월의 월평균 수입·지출과 카테고리별 월평균 지출을 계산한다."""
    _check_months(months)
    transactions = table_id("synthetic_transactions")
    rows = query(
        f"""
        WITH {_PERIOD_CTE.format(transactions=transactions)}
        SELECT p.start_date, p.end_date, t.direction, t.category, t.payment_method,
               SUM(t.amount) AS total,
               COUNT(DISTINCT IF(t.is_recurring, t.merchant, NULL)) AS recurring_merchants
        FROM `{transactions}` AS t
        JOIN period AS p ON t.tx_date BETWEEN p.start_date AND p.end_date
        WHERE t.user_id = @user_id
        GROUP BY p.start_date, p.end_date, t.direction, t.category, t.payment_method
        """,
        {"user_id": user_id, "months": months},
    )
    if not rows:
        raise LookupError(f"거래 내역이 없습니다: {user_id}")
    return summarize_spending(user_id, rows, months)


def summarize_spending(user_id: str, rows: list[Mapping[str, Any]], months: int) -> SpendingSummary:
    """(direction, category, payment_method, total, recurring_merchants) 집계 행을 월평균 요약으로.

    - 카드 실적: 신용·체크카드 출금 합계의 월평균
    - 자동이체 건수: 자동이체로 나가는 정기 지출 가맹점 수 (공과금·통신비·보험 등)
    """
    income_total = sum(r["total"] for r in rows if r["direction"] == "입금")
    outflows = [r for r in rows if r["direction"] == "출금"]
    card_total = -sum(r["total"] for r in outflows if r.get("payment_method") in CARD_METHODS)
    auto_debits = sum(
        r.get("recurring_merchants") or 0 for r in outflows if r.get("payment_method") == "자동이체"
    )
    by_category: dict[str, int] = defaultdict(int)
    for r in rows:
        if r["direction"] == "출금":
            by_category[r["category"]] += -r["total"]

    monthly = {cat: round(total / months) for cat, total in by_category.items()}
    spending = sum(monthly.values())
    income = round(income_total / months)
    categories = [
        CategorySpending(
            category=cat,
            monthly_amount=amount,
            share=round(amount / spending, 4) if spending else 0.0,
        )
        for cat, amount in sorted(monthly.items(), key=lambda kv: -kv[1])
    ]
    return SpendingSummary(
        user_id=user_id,
        period_start=rows[0]["start_date"],
        period_end=rows[0]["end_date"],
        months=months,
        monthly_income=income,
        monthly_spending=spending,
        savings_capacity=income - spending,
        categories=categories,
        monthly_card_spending=round(card_total / months),
        auto_debit_count=auto_debits,
    )


# ---------------------------------------------------------------------------
# estimate_local_currency (탐나는전)
# ---------------------------------------------------------------------------


def estimate_local_currency(
    user_id: str, months: int = DEFAULT_MONTHS, today: date | None = None
) -> LocalCurrencySaving:
    """최근 months 개월 외식·카페·장보기(대형마트 제외) 월평균 지출에 탐나는전 적립률을 적용한다."""
    _check_months(months)
    transactions = table_id("synthetic_transactions")
    rows = query(
        f"""
        WITH {_PERIOD_CTE.format(transactions=transactions)}
        SELECT t.subcategory, t.merchant, -SUM(t.amount) AS total,
               REGEXP_CONTAINS(t.merchant, @excluded) AS excluded
        FROM `{transactions}` AS t
        JOIN period AS p ON t.tx_date BETWEEN p.start_date AND p.end_date
        WHERE t.user_id = @user_id
          AND t.direction = '출금'
          AND t.subcategory IN UNNEST(@subcategories)
        GROUP BY t.subcategory, t.merchant, excluded
        """,
        {
            "user_id": user_id,
            "months": months,
            "subcategories": list(local_currency.ELIGIBLE_SUBCATEGORIES),
            "excluded": "|".join(local_currency.EXCLUDED_MERCHANT_WORDS),
        },
    )
    return local_currency_saving(rows, months, today or date.today())


def local_currency_saving(
    rows: Iterable[Mapping[str, Any]], months: int, today: date
) -> LocalCurrencySaving:
    """(subcategory, merchant, total, excluded) 행 → 월평균 대상 지출과 적립액."""
    policy = local_currency.policy_on(today)
    rows = [r for r in rows if r["total"] and r["total"] > 0]
    included = [r for r in rows if not r.get("excluded")]
    totals: dict[str, int] = defaultdict(int)
    for r in included:
        totals[r["subcategory"]] += r["total"]
    items = sorted(
        (
            LocalCurrencyItem(subcategory=sub, monthly_amount=round(total / months))
            for sub, total in totals.items()
        ),
        key=lambda i: -i.monthly_amount,
    )
    eligible = sum(i.monthly_amount for i in items)
    return LocalCurrencySaving(
        name=local_currency.NAME,
        eligible_monthly_spending=eligible,
        items=items,
        reward_rate=float(policy.reward_rate),
        monthly_payment_cap=policy.monthly_payment_cap,
        monthly_saving=local_currency.monthly_reward(eligible, policy),
        policy_note=policy.note,
        source=local_currency.SOURCE,
        source_links=[
            SourceLink(title=title, date=day, url=url) for title, day, url in local_currency.SOURCES
        ],
        included_merchants=sorted({r["merchant"] for r in included}),
        excluded_merchants=sorted({r["merchant"] for r in rows if r.get("excluded")}),
    )


def local_after_cuts(local: LocalCurrencySaving, cuts: Iterable[Leak]) -> LocalCurrencySaving:
    """계획이 줄이자고 한 새는 돈과 겹치는 탐나는전 대상 지출을 뺀다 (같은 돈을 두 번 세지 않게).

    예: '잦은 카페 소액 결제'(커피) 월 6만 원 중 1만 8,000원을 줄이면, 탐나는전으로 결제할 커피도
    그만큼 줄어 적립액이 1,800원 준다. 새는 돈 가운데 대상 가맹점에서 쓴 몫은 거래마다 알 수 없어
    같은 소분류의 대상 지출 ÷ 새는 돈 월 금액(최대 1) 비율로 나눈다.
    """
    amounts = {i.subcategory: i.monthly_amount for i in local.items}
    reduced = 0
    for leak in cuts:
        item = amounts.get(leak.subcategory or "")
        if not item or leak.reducible_amount <= 0 or leak.monthly_amount <= 0:
            continue
        overlap = min(item, round(leak.reducible_amount * min(1, item / leak.monthly_amount)))
        amounts[leak.subcategory or ""] = item - overlap
        reduced += overlap
    if reduced == 0:
        return local
    items = sorted(
        (
            LocalCurrencyItem(subcategory=sub, monthly_amount=amount)
            for sub, amount in amounts.items()
            if amount > 0
        ),
        key=lambda i: -i.monthly_amount,
    )
    eligible = sum(i.monthly_amount for i in items)
    rate = Decimal(str(local.reward_rate))
    return local.model_copy(
        update={
            "items": items,
            "eligible_monthly_spending": eligible,
            "monthly_saving": local_currency.reward(eligible, rate, local.monthly_payment_cap),
            "reduced_by_cuts": local.reduced_by_cuts + reduced,
        }
    )


# ---------------------------------------------------------------------------
# find_leaks
# ---------------------------------------------------------------------------


def find_leaks(user_id: str, months: int = DEFAULT_MONTHS) -> list[Leak]:
    """새는 돈 후보를 규칙으로 찾는다: 중복 구독, 심야 배달·쇼핑, 잦은 소액 결제.

    줄일 수 있는 금액(reducible_amount)은 초기 추정치다. 지출 분석 에이전트가 조정한다.
    """
    _check_months(months)
    transactions = table_id("synthetic_transactions")
    rows = query(
        f"""
        WITH {_PERIOD_CTE.format(transactions=transactions)}
        SELECT t.tx_id, t.tx_at, t.amount, t.merchant, t.category, t.subcategory,
               t.is_recurring
        FROM `{transactions}` AS t
        JOIN period AS p ON t.tx_date BETWEEN p.start_date AND p.end_date
        WHERE t.user_id = @user_id AND t.direction = '출금'
        ORDER BY t.tx_at DESC
        """,
        {"user_id": user_id, "months": months},
    )
    return detect_leaks(rows, months)


def detect_leaks(rows: list[Mapping[str, Any]], months: int) -> list[Leak]:
    """출금 거래(최신순)에서 새는 돈 후보를 찾는다. 한 거래는 한 항목에만 들어간다.

    구독·육지 항공권은 금액이 작아 TOP 3 밖이어도 화면이 패턴으로 따로 보여 준다.
    """
    used: set[str] = set()
    leaks = [*_subscriptions(rows, months), *_mainland_flights(rows, months)]

    late_night_rules = (
        (
            LeakType.DELIVERY,
            "배달",
            lambda r: r["category"] == "식비" and r["subcategory"] == "배달",
        ),
        (LeakType.LATE_NIGHT, "쇼핑 주문", lambda r: r["category"] == "쇼핑"),
    )
    for leak_type, label, match in late_night_rules:
        txs = [r for r in rows if match(r) and _late_night(r)]
        if len(txs) / months < LATE_NIGHT_MIN_MONTHLY_COUNT:
            continue
        used.update(r["tx_id"] for r in txs)
        leaks.append(
            _leak(
                leak_type,
                txs,
                months,
                reason="밤 9시~새벽 3시 {label}이 월 평균 {count:.0f}회, {amount}입니다.",
                label=label,
                title=_late_night_title(leak_type, txs),
            )
        )

    small: dict[tuple[str, str | None], list[Mapping[str, Any]]] = defaultdict(list)
    for r in rows:
        if r["tx_id"] in used or r["category"] not in SMALL_CATEGORIES:
            continue
        if -r["amount"] <= SMALL_AMOUNT:
            small[(r["category"], r["subcategory"])].append(r)
    for (category, subcategory), txs in small.items():
        if len(txs) / months < SMALL_MIN_MONTHLY_COUNT:
            continue
        leaks.append(
            _leak(
                LeakType.SMALL_FREQUENT,
                txs,
                months,
                reason="{label} 1만 원 이하 결제가 월 평균 {count:.0f}회, {amount}입니다.",
                label=subcategory or category,
                title=f"잦은 {_small_name(category, subcategory)} 소액 결제",
            )
        )

    return sorted(leaks, key=lambda leak: -leak.reducible_amount)


def _late_night(row: Mapping[str, Any]) -> bool:
    """밤 9시~새벽 3시 거래. 결제 시각을 모르는 거래(직접 올린 날짜만 있는 내역)는 뺀다."""
    return row.get("time_known", True) and row["tx_at"].hour in LATE_NIGHT_HOURS


def _small_name(category: str, subcategory: str | None) -> str:
    return SMALL_TITLES.get(subcategory or "", subcategory or category)


def _late_night_title(leak_type: LeakType, txs: list[Mapping[str, Any]]) -> str:
    """예: '심야 배달', '심야 온라인 쇼핑' (세부 분류가 하나일 때만 붙인다)."""
    if leak_type == LeakType.DELIVERY:
        return "심야 배달"
    subcategories = {r["subcategory"] for r in txs}
    sub = subcategories.pop() if len(subcategories) == 1 else None
    return f"심야 {sub} 쇼핑" if sub else "심야 쇼핑"


def _subscriptions(rows: list[Mapping[str, Any]], months: int) -> Iterable[Leak]:
    """정기 구독 전체를 한 항목으로.

    같은 세부 분류(OTT 등)가 겹치거나 구독이 SUBSCRIPTION_MANY 개 이상일 때.

    줄일 수 있는 금액: 겹치는 분류마다 가장 비싼 하나만 남긴 나머지.
    겹치는 것이 없으면 가장 싼 구독 하나.
    """
    txs = [r for r in rows if r["category"] == "구독" and r["is_recurring"]]
    by_merchant: dict[str, int] = defaultdict(int)
    merchant_sub: dict[str, str | None] = {}
    for r in txs:
        by_merchant[r["merchant"]] += -r["amount"]
        merchant_sub[r["merchant"]] = r["subcategory"]
    groups: dict[str | None, list[str]] = defaultdict(list)
    for merchant, sub in merchant_sub.items():
        groups[sub].append(merchant)
    duplicated = {sub: ms for sub, ms in groups.items() if len(ms) >= 2}
    if not duplicated and len(by_merchant) < SUBSCRIPTION_MANY:
        return

    total = round(sum(by_merchant.values()) / months)
    if duplicated:
        reducible = sum(
            round((sum(by_merchant[m] for m in ms) - max(by_merchant[m] for m in ms)) / months)
            for ms in duplicated.values()
        )
    else:
        reducible = round(min(by_merchant.values()) / months)
    names = ", ".join(sorted(by_merchant, key=lambda m: -by_merchant[m]))
    overlap = " ".join(
        f"{sub or '같은 종류'} 서비스 {len(ms)}개가 겹칩니다." for sub, ms in duplicated.items()
    )
    yield Leak(
        leak_type=LeakType.SUBSCRIPTION,
        title=f"구독 {len(by_merchant)}개",
        category="구독",
        subcategory=next(iter(duplicated)) if len(duplicated) == 1 else None,
        monthly_amount=total,
        monthly_count=round(len(txs) / months, 1),
        reducible_amount=min(reducible, total),
        reason=f"정기 구독 {len(by_merchant)}개({names})에 매달 {won(total)}이 나갑니다. "
        + overlap,
        tip=SUBSCRIPTION_TIP,
        evidence_tx_ids=[r["tx_id"] for r in txs[:MAX_EVIDENCE]],
    )


def _mainland_flights(rows: list[Mapping[str, Any]], months: int) -> Iterable[Leak]:
    """제주-육지 왕복 항공권 (제주만의 고정 지출). 도민 할인·특가로 일부를 아낄 수 있다고 본다."""
    txs = [r for r in rows if r["category"] == "교통" and r["subcategory"] == FLIGHT_SUBCATEGORY]
    count = len(txs) / months
    if count < FLIGHT_MIN_MONTHLY_COUNT:
        return
    amount = round(-sum(r["amount"] for r in txs) / months)
    yield Leak(
        leak_type=LeakType.TRANSPORT,
        title="육지 왕복 항공권",
        category="교통",
        subcategory=FLIGHT_SUBCATEGORY,
        monthly_amount=amount,
        monthly_count=round(count, 1),
        reducible_amount=_floor_1000(amount * FLIGHT_REDUCIBLE_RATIO),
        reason=f"제주-육지 왕복 항공권이 월 평균 {count:.0f}회, {won(amount)}입니다.",
        tip=FLIGHT_TIP,
        evidence_tx_ids=[r["tx_id"] for r in txs[:MAX_EVIDENCE]],
    )


def _leak(
    leak_type: LeakType,
    txs: list[Mapping[str, Any]],
    months: int,
    *,
    reason: str,
    label: str,
    title: str,
) -> Leak:
    amount = round(-sum(r["amount"] for r in txs) / months)
    count = len(txs) / months
    subcategories = {r["subcategory"] for r in txs}
    return Leak(
        leak_type=leak_type,
        title=title,
        category=txs[0]["category"],
        subcategory=subcategories.pop() if len(subcategories) == 1 else None,
        monthly_amount=amount,
        monthly_count=round(count, 1),
        reducible_amount=_floor_1000(amount * REDUCIBLE_RATIO[leak_type]),
        reason=reason.format(label=label, count=count, amount=won(amount)),
        evidence_tx_ids=[r["tx_id"] for r in txs[:MAX_EVIDENCE]],
    )


# ---------------------------------------------------------------------------
# search_savings
# ---------------------------------------------------------------------------


def search_savings(
    months: int, monthly_amount: int, age: int | None = None, limit: int = 10
) -> list[SavingsOffer]:
    """저축 기간과 월 납입액에 맞는 적금을 최고 우대 금리 순으로 찾는다.

    - 상품 월 한도(max_limit)보다 많이 넣어야 하면 제외한다.
    - age 를 주면 가입 대상 문구의 나이 조건(예: 만 17세 미만, 만19세~만34세)으로 거른다.
      나이 외 조건(특정 통장 보유, 중소기업 재직 등)은 join_member 원문으로 넘겨
      에이전트가 판단한다.
    - 만기 세후 이자는 기본 금리·최고 금리 두 경우를 계산한다.
    """
    if monthly_amount <= 0:
        raise ValueError("monthly_amount 는 0보다 커야 합니다")
    return filter_savings(list_savings_by_term(months), monthly_amount, age, limit)


def clean_bank_name(name: str) -> str:
    """공시 법인명에서 '주식회사'·'(주)'를 뺀다.

    '주식회사 케이뱅크' → '케이뱅크', '농협은행주식회사' → '농협은행'
    """
    return re.sub(r"\s*(주식회사|\(주\))\s*", " ", name).strip()


_LIMIT_AMOUNT = re.compile(
    r"(\d[\d,]*(?:\.\d+)?)\s*(천만|백만|십만|만|천)?\s*원\s*(?:이하|이내|까지|한도)"
)
_UNITS = {"천만": 10_000_000, "백만": 1_000_000, "십만": 100_000, "만": 10_000, "천": 1_000}
_MONTHLY_LINE = re.compile(r"월|매월|매달")
_LIMIT_WORDS = ("한도", "적립", "납입", "저축", "입금", "가입금액")


def monthly_limit_from_note(note: str | None) -> int | None:
    """etc_note 에서 월 납입 한도(원)를 읽는다. 없으면 None.

    예: '4. 월 적립한도 : 1천원 이상 월 100만원 이하 원단위' → 1,000,000.
    '월'이 들어간 줄에서 납입·적립·한도 문구의 '… 원 이하' 금액 중 가장 작은 값.
    """
    if not note:
        return None
    found: list[int] = []
    for line in note.splitlines():
        if not _MONTHLY_LINE.search(line) or not any(w in line for w in _LIMIT_WORDS):
            continue
        for number, unit in _LIMIT_AMOUNT.findall(line):
            value = float(number.replace(",", "")) * _UNITS.get(unit, 1)
            if value >= 10_000:  # '1천원 이상' 같은 최소 금액은 빼고 한도만
                found.append(int(value))
    return min(found) if found else None


def filter_savings(
    rows: list[Mapping[str, Any]], monthly_amount: int, age: int | None, limit: int
) -> list[SavingsOffer]:
    offers: list[SavingsOffer] = []
    for r in rows:
        if r["base_rate"] is None or r["max_rate"] is None:
            continue
        # 월 한도: 공시 max_limit 이 비어 있으면 기타 안내(etc_note)의 '월 … 이하' 문구에서 읽는다
        monthly_limit = r["max_limit"] or monthly_limit_from_note(r.get("etc_note"))
        if monthly_limit and monthly_amount > monthly_limit:
            continue
        if age is not None and not _age_allowed(r.get("join_member"), age):
            continue
        term, rate_type = r["save_term_months"], r["rate_type"]
        offers.append(
            SavingsOffer(
                fin_co_no=r["fin_co_no"],
                product_code=r["product_code"],
                bank_name=clean_bank_name(r["bank_name"]),
                product_name=" ".join(r["product_name"].split()),
                save_term_months=term,
                reserve_type=r["reserve_type"],
                rate_type=rate_type,
                base_rate=r["base_rate"],
                max_rate=r["max_rate"],
                monthly_deposit=monthly_amount,
                max_monthly_limit=monthly_limit or None,
                join_member=r.get("join_member"),
                special_condition=r.get("special_condition"),
                join_way=r.get("join_way"),
                disclosure_month=r.get("disclosure_month"),
                after_tax_interest_at_base=after_tax(
                    savings_interest(monthly_amount, term, r["base_rate"], rate_type)
                ),
                after_tax_interest_at_max=after_tax(
                    savings_interest(monthly_amount, term, r["max_rate"], rate_type)
                ),
            )
        )
        if len(offers) >= limit:
            break
    return offers


def get_saving_conditions(product_codes: list[str]) -> dict[tuple[str, str], SavingConditions]:
    """구조화된 적금 우대 조건을 (fin_co_no, product_code) 키로 조회한다.

    saving_conditions 테이블은 manage.py extract_saving_conditions 로 만든다.
    테이블이 아직 없으면 빈 dict (상품 비교는 기본 금리로 계산한다).
    """
    if not product_codes:
        return {}
    try:
        rows = query(
            f"""
            SELECT fin_co_no, product_code, monthly_min, monthly_max, terms_months,
                   max_total_bonus, conditions
            FROM `{table_id(CONDITIONS_TABLE)}`
            WHERE product_code IN UNNEST(@codes)
            """,
            {"codes": sorted(set(product_codes))},
        )
    except NotFound:
        logger.warning("%s 테이블이 없습니다. 우대 조건 없이 계산합니다.", CONDITIONS_TABLE)
        return {}
    return {(r["fin_co_no"], r["product_code"]): SavingConditions(**r) for r in rows}


POLICY_TABLE = "youth_policies"
POLICY_EMBEDDING_TABLE = "youth_policy_embeddings"


MAX_POLICY_IDS = 20
REQUIREMENTS_TABLE = "policy_requirements"  # manage.py extract_policy_requirements
POLICY_BASE_COLUMNS = """
    p.policy_id, p.name, p.scope, p.category, p.subcategory, p.supervising_org,
    p.min_age, p.max_age, p.income_condition, p.description, p.support,
    p.extra_qualification, p.excluded_target, p.apply_period, p.apply_url,
    p.ref_url, p.biz_end, p.updated_at, p.ingested_at
"""
_POLICY_COLUMNS = POLICY_BASE_COLUMNS + ", r.requirements AS requirements_json"
# 미리 구조화한 자격 조건 (없으면 판정 때 구조화한다)
_REQUIREMENTS_JOIN = "LEFT JOIN `{requirements}` AS r ON r.policy_id = p.policy_id"


def _policy_doc(row: dict[str, Any]) -> PolicyDoc:
    raw = row.pop("requirements_json", None)
    requirements = PolicyRequirements.model_validate_json(raw) if raw else None
    return PolicyDoc(**row, requirements=requirements)


def get_policies(policy_ids: list[str]) -> list[PolicyDoc]:
    """정책을 ID 로 가져온다 (진행 중인 것만, 요청 순서대로).

    검색과 상관없이 늘 판정할 핵심 사업용. 한 번에 최대 MAX_POLICY_IDS 개.
    """
    if not policy_ids:
        return []
    if len(policy_ids) > MAX_POLICY_IDS:
        raise ValueError(f"policy_ids 는 {MAX_POLICY_IDS}개까지입니다")
    rows = query(
        f"""
        SELECT {_POLICY_COLUMNS}, 0.0 AS distance
        FROM `{table_id(POLICY_TABLE)}` AS p
        {_REQUIREMENTS_JOIN.format(requirements=table_id(REQUIREMENTS_TABLE))}
        WHERE p.policy_id IN UNNEST(@policy_ids) AND p.is_active
        """,
        {"policy_ids": policy_ids},
    )
    order = {pid: i for i, pid in enumerate(policy_ids)}
    return sorted((_policy_doc(r) for r in rows), key=lambda d: order[d.policy_id])


# 재무 목표와 관계있는 분야만 찾는다 (금융·주거·자산형성). 일자리·교육·참여·문화 사업은 뺀다.
# - 온통청년 분야: 주거 > …, 금융･복지･문화(복지문화) > 취약계층 및 금융지원
# - 분야가 '일자리'로 등록된 자산형성 사업(예: 제주 일자리 재형저축 사업)은 이름으로 넣는다
FINANCE_CATEGORY = "주거"
FINANCE_SUBCATEGORY = "금융지원"
FINANCE_NAME = "저축|적금|자산|재형|계좌|대출|보증|월세|전세|주거|주택"


def is_finance_policy(doc: PolicyDoc) -> bool:
    """search_policies 의 분야 조건과 같은 판정 (테스트·설명용)."""
    return bool(
        FINANCE_CATEGORY in (doc.category or "")
        or FINANCE_SUBCATEGORY in (doc.subcategory or "")
        or re.search(FINANCE_NAME, doc.name)
    )


def search_policies(query_text: str, top_k: int = 10) -> list[PolicyDoc]:
    """청년정책을 의미 검색한다 (Vertex AI 임베딩 + BigQuery VECTOR_SEARCH, 진행 중인 정책만).

    금융·주거·자산형성 분야만 찾는다 (is_finance_policy 와 같은 조건).
    정책 벡터는 manage.py embed_youth_policies 로 만든다.
    """
    if not 1 <= top_k <= 50:
        raise ValueError("top_k 는 1~50 이어야 합니다")
    [vector] = embed([query_text], query=True)
    policies = table_id(POLICY_TABLE)
    embeddings = table_id(POLICY_EMBEDDING_TABLE)
    rows = query(
        f"""
        SELECT {_POLICY_COLUMNS}, v.distance
        FROM VECTOR_SEARCH(
            TABLE `{embeddings}`,
            'embedding',
            (SELECT @query_embedding AS embedding),
            top_k => @search_k,
            distance_type => 'COSINE'
        ) AS v
        JOIN `{policies}` AS p ON p.policy_id = v.base.policy_id
        {_REQUIREMENTS_JOIN.format(requirements=table_id(REQUIREMENTS_TABLE))}
        WHERE p.is_active  -- VECTOR_SEARCH 첫 인자에는 JOIN 을 못 쓰므로 넉넉히 찾고 거른다
          AND (
            STRPOS(IFNULL(p.category, ''), @finance_category) > 0
            OR STRPOS(IFNULL(p.subcategory, ''), @finance_subcategory) > 0
            OR REGEXP_CONTAINS(p.name, @finance_name)
          )
        ORDER BY v.distance
        LIMIT @top_k
        """,
        {
            "query_embedding": vector,
            "search_k": top_k * 5,  # 분야 조건으로 거르는 만큼 더 넉넉히
            "top_k": top_k,
            "finance_category": FINANCE_CATEGORY,
            "finance_subcategory": FINANCE_SUBCATEGORY,
            "finance_name": FINANCE_NAME,
        },
    )
    return [_policy_doc(r) for r in rows]


def parse_age_range(text: str | None) -> tuple[int, int] | None:
    """가입 대상 문구에서 나이 범위(이상, 이하)를 뽑는다. 나이 조건이 없으면 None.

    예: '만 17세 미만' → (0, 16), '만19세~만34세' → (19, 34), '만 14세 이상' → (14, 200)
    """
    if not text:
        return None
    s = re.sub(r"\s+", "", text)
    low, high, found = 0, 200, False
    if m := re.search(r"(\d+)세?~만?(\d+)세", s):
        low, high, found = int(m[1]), int(m[2]), True
    for m in re.finditer(r"(\d+)세(이상|미만|이하|초과)", s):
        n, op = int(m[1]), m[2]
        found = True
        if op == "이상":
            low = max(low, n)
        elif op == "초과":
            low = max(low, n + 1)
        elif op == "미만":
            high = min(high, n - 1)
        else:
            high = min(high, n)
    return (low, high) if found else None


def _age_allowed(join_member: str | None, age: int) -> bool:
    age_range = parse_age_range(join_member)
    return age_range is None or age_range[0] <= age <= age_range[1]


def _check_months(months: int) -> None:
    if not 1 <= months <= 12:
        raise ValueError("months 는 1~12 사이여야 합니다")


def _floor_1000(value: float) -> int:
    return int(value // 1000 * 1000)
