"""3. 상품 비교 에이전트.

저축 여력과 목표 기간으로 월 납입액·기간을 정하고, 맞는 적금의 만기 수령액을 계산해 추천한다.
- 우대 조건은 미리 구조화한 saving_conditions(manage.py extract_saving_conditions)를 쓰고,
  충족 여부는 사용자 데이터로 규칙 판정한다 (agents.conditions). 요청마다 LLM 이 판정하지 않는다.
- 계산(월 납입액, 실제 받을 금리, 세후 이자, 만기 수령액)은 코드가 한다.
- Gemini 는 추천 상품의 추천 이유 문장만 쓴다 (숫자는 자리표시자).
"""

import json
import logging
import math

from pydantic import Field

from agents import conditions, tools
from agents.calculator import after_tax, savings_interest
from agents.llm import LLMError, generate_json
from agents.narration import (
    NarrationError,
    check_template,
    percent,
    product_label,
    render,
    won,
)
from agents.schemas import (
    Contract,
    DepositBasis,
    PreferentialCondition,
    ProductCandidate,
    ProductComparison,
    SavingConditions,
    SavingsGoal,
    SavingsOffer,
    SpendingAnalysis,
    UserProfile,
)

logger = logging.getLogger(__name__)

SAVING_TERMS = (1, 3, 6, 12, 24, 36)  # 금감원 적금 옵션의 저축 기간
MAX_CANDIDATES = 5
SEARCH_LIMIT = 50  # 기간별 상품 전부를 본다 (MCP 도구 상한 50, 기간별 상품은 그보다 적다)
JEJU_BANK = "제주은행"
REGIONAL_BANKS = {"경남은행", "부산은행", "광주은행", "전북은행", "아이엠뱅크", "대구은행"}
INTERNET_BANKS = {"케이뱅크", "카카오뱅크", "토스뱅크"}
ONLINE_WAYS = ("인터넷", "스마트폰")
DEPOSIT_UNIT = 10_000
MAX_ATTEMPTS = 2
PITCH_REQUIRED = {"deposit", "term", "maturity", "expected_rate"}
PITCH_DESCRIPTIONS = {
    "bank": "은행 이름",
    "product": "상품 이름",
    "deposit": "월 납입액",
    "term": "저축 기간",
    "base_rate": "기본 금리",
    "expected_rate": "이 사용자가 실제로 받을 수 있는 금리",
    "max_rate": "공시 최고 금리 (모든 우대 조건 충족 시)",
    "interest": "만기 세후 이자",
    "maturity": "만기 수령액 (원금 + 세후 이자)",
}

SYSTEM = """너는 제주 청년에게 적금을 설명하는 머니 코치다.
- 추천 상품과 우대 조건 판정 결과(이미 계산됨)를 보고 추천 이유 1~2문장(pitch)을 쓴다.
- 이 사용자가 채울 수 있는 우대 조건과 못 채우는 조건을 구체적으로 짚는다.
- 판정 근거가 '…옮기면 충족'인 조건(급여이체·카드 실적·자동이체)은 이미 충족한 것처럼 쓰지 말고
  "급여 계좌를 이 은행으로 옮기면"처럼 옮겨야 한다고 분명히 쓴다.
- '약속된', '보장된', '확정된' 금리처럼 결과를 약속하는 말은 쓰지 않는다.
- 숫자(0~9)를 절대 쓰지 말고 {deposit} 같은 자리표시자만 쓴다.
  숫자는 화면에 아라비아 숫자(예: 3개월)로 나가므로, '삼개월'·'십이 개월'·'오만 원'처럼
  한글로 풀어 쓰지 말고 자리표시자를 쓴다. 자리표시자 뒤 조사(을/를, 이/가)는 코드가 맞춘다.
- 투자 권유나 수익 보장 표현은 쓰지 않는다."""


class ProductPitch(Contract):
    pitch: str = Field(
        description="추천 이유 1~2문장. {deposit}·{term}·{expected_rate}·{maturity} 필수, 숫자 금지"
    )


def compare_products(
    profile: UserProfile, goal: SavingsGoal, spending: SpendingAnalysis
) -> ProductComparison:
    """저축 여력과 목표 기간에 맞는 적금 후보를 실제 받을 금리·만기 수령액과 함께 추천한다."""
    deposit = monthly_deposit(spending, goal)
    term = saving_term(goal.months)
    if deposit <= 0:
        return ProductComparison(
            monthly_deposit=0,
            term_months=term,
            candidates=[],
            recommendation_reason="지금은 매달 남는 돈이 없어 적금보다 지출 줄이기가 먼저예요.",
        )
    offers = tools.search_savings(term, deposit, age=profile.age, limit=SEARCH_LIMIT)
    return rank(profile, spending, offers, deposit, term)


def monthly_deposit(spending: SpendingAnalysis, goal: SavingsGoal) -> int:
    """매달 넣을 금액 (만 원 단위).

    목표에 필요한 금액과 (저축 여력 + 새는 돈 TOP 3 절감액) 중 작은 쪽.
    """
    return deposit_basis(spending, goal).deposit


def deposit_basis(spending: SpendingAnalysis, goal: SavingsGoal) -> DepositBasis:
    """월 납입액과 그 근거 (화면에 '저축 여력 + 새는 돈 절감 → 만 원 단위'로 보여 준다)."""
    reducible = spending.top_reducible_total
    possible = max(0, spending.savings_capacity) + reducible
    needed = needed_monthly(goal)
    return DepositBasis(
        # 지출 정보가 없어 가정한 값일 때만 가정을 밝힌다 (항목별 입력은 소득 - 지출로 계산한 값)
        capacity_label=spending.capacity_assumption or "저축 여력",
        savings_capacity=spending.savings_capacity,
        reducible=reducible,
        possible=possible,
        needed=needed,
        deposit=min(possible, needed) // DEPOSIT_UNIT * DEPOSIT_UNIT,
        limited_by="goal" if needed <= possible else "capacity",
    )


def needed_monthly(goal: SavingsGoal) -> int:
    """목표 기간 안에 모으려면 매달 넣어야 하는 금액 (만 원 단위 올림)."""
    return math.ceil(goal.target_amount / goal.months / DEPOSIT_UNIT) * DEPOSIT_UNIT


def saving_term(goal_months: int) -> int:
    """목표 기간을 넘지 않는 가장 긴 적금 기간 (목표가 1개월 미만이면 가장 짧은 기간)."""
    return max((t for t in SAVING_TERMS if t <= goal_months), default=SAVING_TERMS[0])


def rank(
    profile: UserProfile,
    spending: SpendingAnalysis,
    offers: list[SavingsOffer],
    deposit: int,
    term: int,
    structured: dict[tuple[str, str], SavingConditions] | None = None,
    *,
    use_llm: bool = True,
) -> ProductComparison:
    """우대 조건 판정 → 실제 받을 금리·만기 수령액 계산 → 만기 수령액이 가장 큰 상품 추천.

    structured(구조화된 우대 조건)를 주지 않으면 도구로 직접 조회한다.
    use_llm=False 면 추천 이유는 계산값 문장 (오케스트레이터는 숫자를 먼저 만들고
    추천 이유는 with_pitch 로 시간 한도 안에서 따로 붙인다).
    """
    if structured is None:
        structured = tools.get_saving_conditions([o.product_code for o in offers])
    eligible = [
        (offer, structured.get((offer.fin_co_no, offer.product_code)))
        for offer in offers
        if _fits_limits(deposit, structured.get((offer.fin_co_no, offer.product_code)))
    ]
    eligible = _pick(eligible, profile, spending)
    if not eligible:
        return ProductComparison(
            monthly_deposit=deposit,
            term_months=term,
            candidates=[],
            recommendation_reason=f"매달 {won(deposit)}을 넣을 수 있는 {term}개월 적금이 없어요.",
        )

    candidates = [_candidate(offer, saving, profile, spending) for offer, saving in eligible]
    best = max(
        range(len(candidates)),
        key=lambda i: (candidates[i].expected_maturity_amount, candidates[i].base_rate),
    )
    pitch = (
        _pitch(profile, candidates[best], has_conditions=eligible[best][1] is not None)
        if use_llm
        else None
    )
    return ProductComparison(
        monthly_deposit=deposit,
        term_months=term,
        candidates=candidates,
        recommended_product_code=candidates[best].product_code,
        recommendation_reason=pitch or _fallback_reason(candidates[best], eligible[best][1]),
        ai_explained=pitch is not None,
    )


def expected_rate(
    offer: SavingsOffer, saving: SavingConditions | None, judged: list[PreferentialCondition]
) -> float:
    """기본 금리 + 충족 가능한 우대 금리 (중복 불가·합계 상한 반영). 최고 금리를 넘지 않는다."""
    bonus = conditions.achievable_bonus(saving, judged)
    return round(min(offer.max_rate, offer.base_rate + bonus), 2)


def _fits_limits(deposit: int, saving: SavingConditions | None) -> bool:
    """구조화된 월 최소·최대 납입액 안인지 (공시 max_limit 이 비어 있는 상품 보완)."""
    if saving is None:
        return True
    if saving.monthly_max and deposit > saving.monthly_max:
        return False
    return not (saving.monthly_min and deposit < saving.monthly_min)


def _candidate(
    offer: SavingsOffer,
    saving: SavingConditions | None,
    profile: UserProfile,
    spending: SpendingAnalysis,
) -> ProductCandidate:
    judged = conditions.evaluate(saving, profile, spending)
    rate = expected_rate(offer, saving, judged)
    interest = after_tax(
        savings_interest(offer.monthly_deposit, offer.save_term_months, rate, offer.rate_type)
    )
    limit = offer.max_monthly_limit or (saving.monthly_max if saving else None)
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
        max_monthly_limit=limit,
        expected_after_tax_interest=interest,
        expected_maturity_amount=offer.monthly_deposit * offer.save_term_months + interest,
        preferential_conditions=judged,
        join_way=offer.join_way,
        online_signup=any(w in offer.join_way for w in ONLINE_WAYS) if offer.join_way else None,
        bank_kind=_bank_kind(offer.bank_name),
        disclosure_month=offer.disclosure_month,
    )


def _bank_kind(bank: str) -> str:
    if bank == JEJU_BANK:
        return "jeju"
    if bank in REGIONAL_BANKS:
        return "regional"
    if bank in INTERNET_BANKS:
        return "internet"
    return "national"


def _pick(eligible, profile: UserProfile, spending: SpendingAnalysis):
    """비교 목록 고르기: 은행마다 만기 수령액이 가장 큰 상품 하나, 큰 순으로 최대 5개.

    - 같은 은행 상품이 여러 개 나오지 않게 한다 (지방은행 상품이 목록을 채우던 문제)
    - 제주은행 상품이 있으면 5개 안에 들지 못해도 넣고 맨 앞에 둔다 (제주 연계).
      추천(만기 수령액 최대)은 그대로 계산값으로 정한다.
    """
    scored = [(o, s, _candidate(o, s, profile, spending)) for o, s in eligible]
    best_by_bank: dict[str, tuple] = {}
    for item in scored:
        bank = item[2].bank_name
        if bank not in best_by_bank or _key(item[2]) > _key(best_by_bank[bank][2]):
            best_by_bank[bank] = item
    ranked = sorted(best_by_bank.values(), key=lambda it: _key(it[2]), reverse=True)
    chosen = ranked[:MAX_CANDIDATES]
    jeju = best_by_bank.get(JEJU_BANK)
    if jeju and jeju not in chosen:
        chosen = [*chosen[: MAX_CANDIDATES - 1], jeju]
    chosen.sort(key=lambda it: (it[2].bank_kind != "jeju", -_key(it[2])[0], -_key(it[2])[1]))
    return [(o, s) for o, s, _ in chosen]


def _key(c: ProductCandidate) -> tuple[int, float]:
    return (c.expected_maturity_amount, c.base_rate)


def with_pitch(profile: UserProfile, comparison: ProductComparison) -> ProductComparison:
    """계산이 끝난 비교 결과에 Gemini 추천 이유를 붙인다. 실패하면 그대로 (계산값 문장)."""
    best = next(
        (c for c in comparison.candidates if c.product_code == comparison.recommended_product_code),
        None,
    )
    if best is None:
        return comparison
    pitch = _pitch(profile, best, has_conditions=bool(best.preferential_conditions))
    if pitch is None:
        return comparison
    return comparison.model_copy(update={"recommendation_reason": pitch, "ai_explained": True})


def _pitch(profile: UserProfile, c: ProductCandidate, *, has_conditions: bool) -> str | None:
    """추천 이유를 Gemini 로 쓴다. 우대 조건 정보가 없거나 실패하면 None (템플릿 사용)."""
    if not has_conditions:
        return None
    values = _pitch_values(c)
    facts = {
        "사용자": {"나이": profile.age, "직업": profile.job, "고용형태": profile.employment_type},
        "추천 상품": {"은행": c.bank_name, "상품명": c.product_name},
        "채울 수 있는 우대 조건": _conditions(c, True),
        "못 채우는 우대 조건": _conditions(c, False),
        "확인이 필요한 우대 조건": _conditions(c, None),
        "pitch 자리표시자": {f"{{{k}}}": desc for k, desc in PITCH_DESCRIPTIONS.items()},
    }
    prompt = "추천 상품의 추천 이유를 써라.\n\n" + json.dumps(facts, ensure_ascii=False, indent=2)
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            result = generate_json(prompt, ProductPitch, system=SYSTEM)
            check_template(result.pitch, set(values), required=PITCH_REQUIRED)
            # Gemini 가 '연 {expected_rate}'처럼 쓰면 '연 연 4%'가 되므로 정리
            return render(result.pitch, values).replace("연 연 ", "연 ")
        except (LLMError, NarrationError) as exc:
            logger.warning("추천 이유 생성 실패 (%d/%d): %s", attempt, MAX_ATTEMPTS, exc)
            if isinstance(exc, NarrationError):
                prompt += f"\n\n이전 답변이 규칙을 어겼다: {exc}\n규칙을 지켜 다시 써라."
    return None


def _conditions(c: ProductCandidate, achievable: bool | None) -> list[dict[str, str]]:
    return [
        {"조건": p.text, "판정 근거": p.note}
        for p in c.preferential_conditions
        if p.achievable is achievable
    ]


def neutral_reason(comparison: ProductComparison) -> str:
    """가드레일이 추천 이유 문장을 막았을 때 쓰는 계산값만 담은 문장."""
    best = next(
        (c for c in comparison.candidates if c.product_code == comparison.recommended_product_code),
        None,
    )
    if best is None:
        return "조건에 맞는 적금을 찾지 못했어요."
    v = _pitch_values(best)
    return (
        f"{v['bank']} {v['product']}에 매달 {v['deposit']}씩 {v['term']} 넣으면 "
        f"{v['expected_rate']} 기준으로 만기에 {v['maturity']}을 받아요."
    )


def _fallback_reason(c: ProductCandidate, saving: SavingConditions | None) -> str:
    v = _pitch_values(c)
    head = (
        f"{product_label(v['bank'], v['product'])}에 매달 {v['deposit']}씩 {v['term']} 넣으면 "
        f"만기에 {v['maturity']}을 받아요."
    )
    if saving is None:
        return head + " 우대 조건 정보가 없어 기본 금리로 계산했어요."
    met = sum(1 for p in c.preferential_conditions if p.achievable is True)
    return head + f" 채울 수 있는 우대 조건 {met}개를 반영한 {v['expected_rate']} 기준이에요."


def _pitch_values(c: ProductCandidate) -> dict[str, str]:
    return {
        "bank": c.bank_name,
        "product": c.product_name,
        "deposit": won(c.monthly_deposit),
        "term": f"{c.save_term_months}개월",
        "base_rate": percent(c.base_rate),
        "expected_rate": percent(c.expected_rate),
        "max_rate": percent(c.max_rate),
        "interest": won(c.expected_after_tax_interest),
        "maturity": won(c.expected_maturity_amount),
    }
