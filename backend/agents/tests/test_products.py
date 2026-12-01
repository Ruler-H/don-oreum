"""상품 비교 에이전트 테스트. Gemini·적금 검색·우대 조건 테이블은 mock 한다."""

from datetime import date
from unittest.mock import patch

import pytest

from agents import products
from agents.calculator import after_tax, savings_interest
from agents.llm import LLMError
from agents.products import ProductPitch
from agents.schemas import (
    ConditionType,
    ExtractedCondition,
    Leak,
    LeakType,
    SavingConditions,
    SavingsGoal,
    SavingsOffer,
    SpendingAnalysis,
)
from agents.tests.test_spending import PROFILE

GOAL = SavingsGoal(description="1년 비상금 1,000만 원", target_amount=10_000_000, months=12)


def analysis(capacity, reducibles=(167_000, 83_000, 21_000, 14_900), card=200_000):
    leaks = [
        Leak(
            leak_type=LeakType.OTHER,
            category="식비",
            monthly_amount=r,
            monthly_count=1,
            reducible_amount=r,
            reason="",
        )
        for r in reducibles
    ]
    return SpendingAnalysis(
        user_id="u001",
        period_start=date(2026, 9, 1),
        period_end=date(2026, 11, 30),
        monthly_income=2_000_000,
        monthly_spending=2_000_000 - capacity,
        savings_capacity=capacity,
        category_breakdown=[],
        leaks=leaks,
        monthly_card_spending=card,
        auto_debit_count=2,
    )


def offer(code, base=3.0, max_rate=5.0, deposit=500_000, limit=1_000_000):
    return SavingsOffer(
        fin_co_no="0010001",
        product_code=code,
        bank_name=f"{code}은행",
        product_name=f"{code} 적금",
        save_term_months=12,
        reserve_type="자유적립식",
        rate_type="단리",
        base_rate=base,
        max_rate=max_rate,
        monthly_deposit=deposit,
        max_monthly_limit=limit,
        after_tax_interest_at_base=0,
        after_tax_interest_at_max=0,
    )


def cond(kind, bonus, **kwargs):
    return ExtractedCondition(condition_type=kind, description="조건", rate_bonus=bonus, **kwargs)


# A: 급여이체(충족) 1.0 + 카드 50만(미달, 사용 20만) 1.0 → 실제 4.0% (최고 5.0%)
SAVING_A = SavingConditions(
    fin_co_no="0010001",
    product_code="A",
    conditions=[
        cond(ConditionType.SALARY_TRANSFER, 1.0, required_amount=500_000),
        cond(ConditionType.CARD_USAGE, 1.0, required_amount=500_000),
    ],
)
# B: 한도가 월 30만이라 월 50만 납입은 불가
SAVING_B = SavingConditions(fin_co_no="0010001", product_code="B", monthly_max=300_000)

PITCH = ProductPitch(
    pitch="{bank} {product}에 {deposit}씩 {term} 넣으면 {expected_rate}로 {maturity}를 받아요."
)


def run_rank(offers, structured, *responses):
    with (
        patch.object(products.tools, "get_saving_conditions", return_value=structured) as get,
        patch.object(products, "generate_json", side_effect=list(responses)) as llm,
    ):
        result = products.rank(PROFILE, analysis(330_000), offers, 500_000, 12)
    return result, llm, get


# ---------------------------------------------------------------------------
# 월 납입액 · 기간
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("capacity", "goal", "expected"),
    [
        # 여력 33만 + TOP 3 절감 27.1만 = 60.1만 < 목표에 필요한 83.4만 → 60만
        (330_000, GOAL, 600_000),
        # 목표 월 30만이면 여력이 남아도 30만
        (330_000, SavingsGoal(description="", target_amount=3_600_000, months=12), 300_000),
        # 적자면 새는 돈 절감액만으로 (4위 14,900 원은 제외)
        (-100_000, GOAL, 270_000),
    ],
)
def test_월_납입액은_목표_필요액과_저축_가능액_중_작은_쪽(capacity, goal, expected):
    assert products.monthly_deposit(analysis(capacity), goal) == expected


def test_만_원이_안_되면_월_납입액은_0():
    assert products.monthly_deposit(analysis(-300_000, reducibles=(5_000,)), GOAL) == 0


@pytest.mark.parametrize(("goal_months", "term"), [(12, 12), (18, 12), (24, 24), (48, 36), (2, 1)])
def test_목표_기간을_넘지_않는_가장_긴_적금_기간(goal_months, term):
    assert products.saving_term(goal_months) == term


# ---------------------------------------------------------------------------
# 실제 받을 금리 · 만기 수령액 · 추천
# ---------------------------------------------------------------------------


def test_최고_금리가_아니라_사용자가_채울_수_있는_우대만_반영한다():
    result, _, get = run_rank([offer("A")], {("0010001", "A"): SAVING_A}, PITCH)

    get.assert_called_once_with(["A"])
    [a] = result.candidates
    assert a.max_rate == 5.0
    assert a.expected_rate == 4.0  # 급여이체만 충족, 카드 실적 미달
    assert [p.achievable for p in a.preferential_conditions] == [True, False]
    assert a.preferential_conditions[1].note == "월 카드 사용 20만 원이 기준 50만 원보다 적음"
    assert a.expected_after_tax_interest == after_tax(savings_interest(500_000, 12, 4.0, "단리"))
    assert a.expected_maturity_amount == 6_000_000 + a.expected_after_tax_interest


def test_구조화된_월_한도를_넘는_상품은_뺀다():
    structured = {("0010001", "A"): SAVING_A, ("0010001", "B"): SAVING_B}

    result, _, _ = run_rank([offer("B", limit=None), offer("A")], structured, PITCH)

    assert [c.product_code for c in result.candidates] == ["A"]


def test_만기_수령액이_가장_큰_상품을_추천하고_이유는_계산값으로_채운다():
    offers = [offer("C", base=3.8, max_rate=3.8), offer("A")]

    result, llm, _ = run_rank(offers, {("0010001", "A"): SAVING_A}, PITCH)

    a = next(c for c in result.candidates if c.product_code == "A")
    assert result.recommended_product_code == "A"  # 4.0% > 3.8%
    assert result.ai_explained is True
    assert result.recommendation_reason == (
        "A은행 A 적금에 50만 원씩 12개월 넣으면 연 4%로 "
        f"{products.won(a.expected_maturity_amount)}을 받아요."
    )
    prompt = llm.call_args.args[0]
    assert "못 채우는 우대 조건" in prompt
    assert "월 카드 사용 20만 원" in prompt


def test_우대_조건_정보가_없으면_기본_금리로_계산하고_Gemini_를_부르지_않는다():
    result, llm, _ = run_rank([offer("A")], {})

    llm.assert_not_called()
    assert result.candidates[0].expected_rate == 3.0
    assert result.ai_explained is False
    assert "기본 금리로 계산" in result.recommendation_reason


def test_Gemini_가_실패하면_템플릿_이유를_쓴다():
    result, llm, _ = run_rank(
        [offer("A")], {("0010001", "A"): SAVING_A}, LLMError("down"), LLMError("down")
    )

    assert llm.call_count == 2
    assert result.ai_explained is False
    assert "우대 조건 1개를 반영한 연 4%" in result.recommendation_reason


@pytest.mark.parametrize(
    "pitch",
    [
        "{deposit}씩 {term} 넣어요",  # 금리·만기 수령액 누락
        "매달 50만 원씩 {deposit} {term} {expected_rate} {maturity}",  # 숫자 직접 사용
    ],
)
def test_규칙을_어긴_이유는_다시_요청하고_그래도_틀리면_템플릿(pitch):
    bad = ProductPitch(pitch=pitch)

    result, llm, _ = run_rank([offer("A")], {("0010001", "A"): SAVING_A}, bad, bad)

    assert llm.call_count == 2
    assert "규칙을 어겼다" in llm.call_args_list[1].args[0]
    assert result.ai_explained is False


def test_조건에_맞는_적금이_없으면_빈_후보와_이유를_돌려준다():
    result, _, _ = run_rank([], {})

    assert result.candidates == []
    assert result.recommended_product_code is None
    assert "50만 원" in result.recommendation_reason


# ---------------------------------------------------------------------------
# compare_products
# ---------------------------------------------------------------------------


def test_compare_products_는_기간_월_납입액_나이로_적금을_찾는다():
    with (
        patch.object(
            products.tools, "search_savings", return_value=[offer("A", deposit=600_000)]
        ) as search,
        patch.object(products.tools, "get_saving_conditions", return_value={}),
    ):
        result = products.compare_products(PROFILE, GOAL, analysis(330_000))

    search.assert_called_once_with(12, 600_000, age=26, limit=products.SEARCH_LIMIT)
    assert result.monthly_deposit == 600_000
    assert result.recommended_product_code == "A"


def test_저축_여력이_없으면_상품을_찾지_않는다():
    with patch.object(products.tools, "search_savings") as search:
        result = products.compare_products(PROFILE, GOAL, analysis(-300_000, reducibles=()))

    search.assert_not_called()
    assert result.candidates == []
    assert result.recommendation_reason


def test_연_이_겹치지_않게_정리한다():
    pitch = ProductPitch(pitch="{deposit}씩 {term} 넣으면 연 {expected_rate}로 {maturity}")

    result, _, _ = run_rank([offer("A")], {("0010001", "A"): SAVING_A}, pitch)

    assert "연 연" not in result.recommendation_reason
    assert "연 4%로" in result.recommendation_reason


def test_월_납입액_근거는_저축_여력과_새는_돈_절감을_보여_준다():
    # 저축 여력 53만 2,800원 + 새는 돈 8만 7,000원 = 61만 9,800원 → 만 원 단위 61만 원
    spending = analysis(532_800, reducibles=(50_000, 25_000, 12_000))
    goal = SavingsGoal(description="2년 3,000만 원", target_amount=30_000_000, months=24)

    basis = products.deposit_basis(spending, goal)

    assert (basis.savings_capacity, basis.reducible, basis.possible) == (532_800, 87_000, 619_800)
    assert basis.needed == 1_250_000
    assert basis.deposit == products.monthly_deposit(spending, goal) == 610_000
    assert basis.limited_by == "capacity"
    assert basis.capacity_label == "저축 여력"


def test_은행마다_한_상품만_만기액_큰_순으로_제주은행은_있으면_맨_앞():
    def bank_offer(code, bank, base, way="인터넷,스마트폰"):
        return offer(code, base=base, max_rate=base).model_copy(
            update={"bank_name": bank, "join_way": way}
        )

    offers = [
        bank_offer("G1", "경남은행", 4.0),
        bank_offer("G2", "경남은행", 3.9),
        bank_offer("G3", "경남은행", 3.8),
        bank_offer("K", "케이뱅크", 3.7, "스마트폰"),
        bank_offer("B", "부산은행", 3.6),
        bank_offer("S", "신한은행", 3.5, "영업점"),
        bank_offer("W", "우리은행", 3.4),
        bank_offer("J", "제주은행", 2.0),  # 만기액으로는 6등이지만 넣는다
    ]

    result, _, _ = run_rank(offers, {}, PITCH)

    codes = [c.product_code for c in result.candidates]
    assert codes == ["J", "G1", "K", "B", "S"]
    assert result.recommended_product_code == "G1"  # 추천은 계산값 그대로
    kinds = {c.product_code: c.bank_kind for c in result.candidates}
    assert kinds == {
        "J": "jeju",
        "G1": "regional",
        "K": "internet",
        "B": "regional",
        "S": "national",
    }
    online = {c.product_code: c.online_signup for c in result.candidates}
    assert online["S"] is False and online["K"] is True


@pytest.mark.parametrize(
    ("raw", "clean"),
    [
        ("주식회사 케이뱅크", "케이뱅크"),
        ("농협은행주식회사", "농협은행"),
        ("토스뱅크 주식회사", "토스뱅크"),
        ("제주은행", "제주은행"),
    ],
)
def test_은행_이름에서_주식회사를_뺀다(raw, clean):
    from agents.tools import clean_bank_name

    assert clean_bank_name(raw) == clean
