"""3. 상품 비교 에이전트.

저축 여력과 목표 기간으로 월 납입액·기간을 정하고, 맞는 적금의 만기 수령액을 계산해 추천한다.
- 계산(월 납입액, 예상 금리, 세후 이자, 만기 수령액)은 코드가 한다.
- Gemini 는 우대 조건 원문을 읽고 사용자가 충족할 수 있는지 판정하고, 추천 이유 문장을 쓴다.
  우대 금리는 원문에서 뽑은 값을 쓰되 '기본 금리 ≤ 예상 금리 ≤ 최고 금리'로 묶는다.
"""

import json
import logging
import math

from pydantic import Field

from agents import tools
from agents.calculator import after_tax, savings_interest
from agents.llm import LLMError, generate_json
from agents.narration import NarrationError, check_template, percent, render, won
from agents.schemas import (
    Contract,
    PreferentialCondition,
    ProductCandidate,
    ProductComparison,
    SavingsGoal,
    SavingsOffer,
    SpendingAnalysis,
    UserProfile,
)

logger = logging.getLogger(__name__)

SAVING_TERMS = (1, 3, 6, 12, 24, 36)  # 금감원 적금 옵션의 저축 기간
MAX_CANDIDATES = 5
DEPOSIT_UNIT = 10_000
MAX_ATTEMPTS = 2
PITCH_REQUIRED = {"deposit", "term", "maturity"}
PITCH_FIELDS = {
    "bank",
    "product",
    "deposit",
    "term",
    "base_rate",
    "expected_rate",
    "interest",
    "maturity",
}

SYSTEM = """너는 적금 우대 조건을 판정하는 분석가다.
- 우대 조건 원문(special_condition)을 조건별로 나누고,
  원문에 적힌 우대 금리(%p)를 rate_bonus 에 넣는다.
  원문에 금리가 없으면 rate_bonus 는 null.
- 사용자 정보만으로 충족할 수 있으면 achievable=true, 명백히 못 하면 false, 알 수 없으면 null.
  (예: 급여 이체는 직장인이면 true. 카드 실적·마케팅 동의처럼 행동으로 채울 수 있는 것은
  note 에 방법을 적고 null)
- pitch 는 이 상품을 추천한다면 쓸 1~2문장이다. 숫자(0~9)를 절대 쓰지 말고 자리표시자만 쓴다.
- 투자 권유나 수익 보장 표현은 쓰지 않는다."""


class OfferJudgement(Contract):
    offer_no: int = Field(ge=1, description="상품 번호")
    conditions: list[PreferentialCondition] = Field(description="우대 조건별 판정")
    pitch: str = Field(
        description="추천 이유 1~2문장. {deposit}·{term}·{maturity} 를 반드시 포함, 숫자 금지"
    )


class ProductJudgement(Contract):
    offers: list[OfferJudgement]


def compare_products(
    profile: UserProfile, goal: SavingsGoal, spending: SpendingAnalysis
) -> ProductComparison:
    """저축 여력과 목표 기간에 맞는 적금 후보를 만기 수령액과 함께 추천한다."""
    deposit = monthly_deposit(spending, goal)
    term = saving_term(goal.months)
    if deposit <= 0:
        return ProductComparison(
            monthly_deposit=0,
            term_months=term,
            candidates=[],
            recommendation_reason="지금은 매달 남는 돈이 없어 적금보다 지출 줄이기가 먼저예요.",
        )
    offers = tools.search_savings(term, deposit, age=profile.age, limit=MAX_CANDIDATES)
    return rank(profile, spending, offers, deposit, term)


def monthly_deposit(spending: SpendingAnalysis, goal: SavingsGoal) -> int:
    """매달 넣을 금액 (만 원 단위).

    목표에 필요한 금액과 (저축 여력 + 새는 돈 TOP 3 절감액) 중 작은 쪽.
    """
    possible = max(0, spending.savings_capacity) + spending.top_reducible_total
    needed = math.ceil(goal.target_amount / goal.months / DEPOSIT_UNIT) * DEPOSIT_UNIT
    return min(possible, needed) // DEPOSIT_UNIT * DEPOSIT_UNIT


def saving_term(goal_months: int) -> int:
    """목표 기간을 넘지 않는 가장 긴 적금 기간 (목표가 1개월 미만이면 가장 짧은 기간)."""
    return max((t for t in SAVING_TERMS if t <= goal_months), default=SAVING_TERMS[0])


def rank(
    profile: UserProfile,
    spending: SpendingAnalysis,
    offers: list[SavingsOffer],
    deposit: int,
    term: int,
) -> ProductComparison:
    """후보마다 예상 금리·만기 수령액을 계산하고, 만기 수령액이 가장 큰 상품을 추천한다."""
    if not offers:
        return ProductComparison(
            monthly_deposit=deposit,
            term_months=term,
            candidates=[],
            recommendation_reason=f"매달 {won(deposit)}을 넣을 수 있는 {term}개월 적금이 없어요.",
        )
    judgement = _judge(profile, spending, offers)
    candidates = [
        _candidate(offer, judgement[i].conditions if judgement else [])
        for i, offer in enumerate(offers)
    ]
    best = max(
        range(len(candidates)),
        key=lambda i: (candidates[i].expected_maturity_amount, candidates[i].base_rate),
    )
    values = _pitch_values(candidates[best])
    reason = (
        render(judgement[best].pitch, values)
        if judgement
        else (
            f"{values['bank']} {values['product']}에 매달 {values['deposit']}씩 "
            f"{values['term']} 넣으면 만기에 {values['maturity']}을 받아요. "
            "우대 조건은 확인하지 못해 기본 금리로 계산했어요."
        )
    )
    return ProductComparison(
        monthly_deposit=deposit,
        term_months=term,
        candidates=candidates,
        recommended_product_code=candidates[best].product_code,
        recommendation_reason=reason,
        ai_explained=judgement is not None,
    )


def expected_rate(offer: SavingsOffer, conditions: list[PreferentialCondition]) -> float:
    """기본 금리 + 충족 가능한 우대 금리. 최고 금리를 넘지 않는다."""
    bonus = sum(c.rate_bonus or 0 for c in conditions if c.achievable is True)
    return round(min(offer.max_rate, offer.base_rate + bonus), 2)


def _candidate(offer: SavingsOffer, conditions: list[PreferentialCondition]) -> ProductCandidate:
    rate = expected_rate(offer, conditions)
    interest = after_tax(
        savings_interest(offer.monthly_deposit, offer.save_term_months, rate, offer.rate_type)
    )
    return ProductCandidate(
        fin_co_no=offer.fin_co_no,
        product_code=offer.product_code,
        bank_name=offer.bank_name,
        product_name=offer.product_name,
        save_term_months=offer.save_term_months,
        reserve_type=offer.reserve_type,
        rate_type=offer.rate_type,
        base_rate=offer.base_rate,
        max_rate=offer.max_rate,
        expected_rate=rate,
        monthly_deposit=offer.monthly_deposit,
        max_monthly_limit=offer.max_monthly_limit,
        expected_after_tax_interest=interest,
        expected_maturity_amount=offer.monthly_deposit * offer.save_term_months + interest,
        preferential_conditions=conditions,
    )


def _judge(
    profile: UserProfile, spending: SpendingAnalysis, offers: list[SavingsOffer]
) -> list[OfferJudgement] | None:
    """상품 순서대로 판정 결과를 돌려준다. 실패하면 None (기본 금리로 계산)."""
    prompt = _prompt(profile, spending, offers)
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            # 같은 입력이면 같은 판정이 나오도록 temperature 0
            result = generate_json(prompt, ProductJudgement, system=SYSTEM, temperature=0)
            by_no = {j.offer_no: j for j in result.offers}
            if sorted(by_no) != list(range(1, len(offers) + 1)):
                raise NarrationError(f"offer_no 는 1~{len(offers)} 가 하나씩 있어야 합니다")
            for j in by_no.values():
                check_template(j.pitch, PITCH_FIELDS, required=PITCH_REQUIRED)
            return [by_no[i + 1] for i in range(len(offers))]
        except (LLMError, NarrationError) as exc:
            logger.warning("우대 조건 판정 실패 (%d/%d): %s", attempt, MAX_ATTEMPTS, exc)
            if isinstance(exc, NarrationError):
                prompt += f"\n\n이전 답변이 규칙을 어겼다: {exc}\n규칙을 지켜 다시 써라."
    return None


def _prompt(profile: UserProfile, spending: SpendingAnalysis, offers: list[SavingsOffer]) -> str:
    facts = {
        "사용자": {
            "나이": profile.age,
            "거주지": profile.region,
            "직업": profile.job,
            "고용형태": profile.employment_type,
            "급여일": f"매달 {profile.pay_day}일",
            "주거": profile.housing_type,
            "자가용": profile.has_car,
            "지출이 큰 카테고리": [c.category for c in spending.category_breakdown[:5]],
        },
        "상품": [
            {
                "offer_no": i + 1,
                "은행": o.bank_name,
                "상품명": o.product_name,
                "적립 방식": o.reserve_type,
                "기본 금리": o.base_rate,
                "최고 금리": o.max_rate,
                "가입 대상": o.join_member,
                "special_condition": o.special_condition,
            }
            for i, o in enumerate(offers)
        ],
        "pitch 자리표시자": {f"{{{k}}}": desc for k, desc in _PITCH_DESCRIPTIONS.items()},
    }
    return "각 상품의 우대 조건을 판정하고 pitch 를 써라.\n\n" + json.dumps(
        facts, ensure_ascii=False, indent=2
    )


_PITCH_DESCRIPTIONS = {
    "bank": "은행 이름",
    "product": "상품 이름",
    "deposit": "월 납입액",
    "term": "저축 기간",
    "base_rate": "기본 금리",
    "expected_rate": "사용자가 받을 예상 금리",
    "interest": "만기 세후 이자",
    "maturity": "만기 수령액 (원금 + 세후 이자)",
}


def _pitch_values(c: ProductCandidate) -> dict[str, str]:
    return {
        "bank": c.bank_name,
        "product": c.product_name,
        "deposit": won(c.monthly_deposit),
        "term": f"{c.save_term_months}개월",
        "base_rate": percent(c.base_rate),
        "expected_rate": percent(c.expected_rate),
        "interest": won(c.expected_after_tax_interest),
        "maturity": won(c.expected_maturity_amount),
    }
