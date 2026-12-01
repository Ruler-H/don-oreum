"""상품 비교 에이전트 테스트. Gemini(generate_json)와 적금 검색 도구는 mock 한다."""

from datetime import date
from unittest.mock import patch

import pytest

from agents import products
from agents.calculator import after_tax, savings_interest
from agents.llm import LLMError
from agents.products import OfferJudgement, ProductJudgement
from agents.schemas import (
    Leak,
    LeakType,
    PreferentialCondition,
    SavingsGoal,
    SavingsOffer,
    SpendingAnalysis,
)
from agents.tests.test_spending import PROFILE

GOAL = SavingsGoal(description="1년 비상금 1,000만 원", target_amount=10_000_000, months=12)


def analysis(capacity, reducibles=(167_000, 83_000, 21_000, 14_900)):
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
    )


def offer(code, base=3.0, max_rate=5.0, deposit=500_000, rate_type="단리"):
    return SavingsOffer(
        fin_co_no="0010001",
        product_code=code,
        bank_name=f"{code}은행",
        product_name=f"{code} 적금",
        save_term_months=12,
        reserve_type="자유적립식",
        rate_type=rate_type,
        base_rate=base,
        max_rate=max_rate,
        monthly_deposit=deposit,
        max_monthly_limit=1_000_000,
        join_member="실명의 개인",
        special_condition="1. 급여이체 0.5%p 2. 카드 실적 1.5%p",
        after_tax_interest_at_base=0,
        after_tax_interest_at_max=0,
    )


def cond(bonus, achievable):
    return PreferentialCondition(text="조건", rate_bonus=bonus, achievable=achievable)


PITCH = "{bank} {product}에 {deposit}씩 {term} 넣으면 {maturity}를 받아요."


def judgement(*conditions_per_offer, pitch=PITCH):
    return ProductJudgement(
        offers=[
            OfferJudgement(offer_no=i + 1, conditions=list(c), pitch=pitch)
            for i, c in enumerate(conditions_per_offer)
        ]
    )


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
# 예상 금리 · 만기 수령액 · 추천
# ---------------------------------------------------------------------------


def test_예상_금리는_충족_가능한_우대만_더하고_최고_금리를_넘지_않는다():
    o = offer("A", base=3.0, max_rate=4.0)

    assert products.expected_rate(o, [cond(0.5, True), cond(1.5, None), cond(1.0, False)]) == 3.5
    assert products.expected_rate(o, [cond(0.8, True), cond(0.7, True)]) == 4.0


def run_rank(offers, *responses):
    with patch.object(products, "generate_json", side_effect=list(responses)) as llm:
        result = products.rank(PROFILE, analysis(330_000), offers, 500_000, 12)
    return result, llm


def test_만기_수령액은_계산기로_구하고_가장_큰_상품을_추천한다():
    offers = [offer("A", base=3.0, max_rate=5.0), offer("B", base=3.5, max_rate=4.0)]

    result, _ = run_rank(offers, judgement([cond(2.0, True)], [cond(0.5, None)]))

    a, b = result.candidates
    assert a.expected_rate == 5.0
    assert a.expected_after_tax_interest == after_tax(savings_interest(500_000, 12, 5.0, "단리"))
    assert a.expected_maturity_amount == 6_000_000 + a.expected_after_tax_interest
    assert b.expected_rate == 3.5
    assert result.recommended_product_code == "A"
    assert result.ai_explained is True
    assert result.recommendation_reason == (
        "A은행 A 적금에 50만 원씩 12개월 넣으면 "
        f"{products.won(a.expected_maturity_amount)}을 받아요."
    )


def test_Gemini_가_실패하면_기본_금리로_계산하고_템플릿_이유를_쓴다():
    offers = [offer("A", base=3.0, max_rate=5.0)]

    result, llm = run_rank(offers, LLMError("down"), LLMError("down"))

    assert llm.call_count == 2
    assert result.ai_explained is False
    [a] = result.candidates
    assert a.expected_rate == 3.0
    assert a.preferential_conditions == []
    assert "기본 금리로 계산" in result.recommendation_reason


@pytest.mark.parametrize(
    "bad",
    [
        judgement([cond(1.0, True)]),  # 상품 2개인데 판정 1개
        judgement([cond(1.0, True)], [], pitch="{deposit}씩 넣어요"),  # 만기 수령액 누락
        judgement([cond(1.0, True)], [], pitch="매달 50만 원씩 넣으면 {deposit} {term} {maturity}"),
    ],
)
def test_규칙을_어긴_판정은_다시_요청하고_그래도_틀리면_쓰지_않는다(bad):
    result, llm = run_rank([offer("A"), offer("B")], bad, bad)

    assert llm.call_count == 2
    assert "규칙을 어겼다" in llm.call_args_list[1].args[0]
    assert all(c.expected_rate == c.base_rate for c in result.candidates)


def test_판정은_temperature_0_으로_요청한다():
    _, llm = run_rank([offer("A")], judgement([]))

    assert llm.call_args.kwargs["temperature"] == 0


# ---------------------------------------------------------------------------
# compare_products
# ---------------------------------------------------------------------------


def test_compare_products_는_기간_월_납입액_나이로_적금을_찾는다():
    with (
        patch.object(
            products.tools, "search_savings", return_value=[offer("A", deposit=600_000)]
        ) as search,
        patch.object(products, "generate_json", return_value=judgement([])),
    ):
        result = products.compare_products(PROFILE, GOAL, analysis(330_000))

    search.assert_called_once_with(12, 600_000, age=26, limit=products.MAX_CANDIDATES)
    assert result.monthly_deposit == 600_000
    assert result.recommended_product_code == "A"


def test_저축_여력이_없으면_상품을_찾지_않는다():
    with patch.object(products.tools, "search_savings") as search:
        result = products.compare_products(PROFILE, GOAL, analysis(-300_000, reducibles=()))

    search.assert_not_called()
    assert result.candidates == []
    assert result.recommendation_reason


def test_조건에_맞는_적금이_없으면_빈_후보와_이유를_돌려준다():
    with patch.object(products.tools, "search_savings", return_value=[]):
        result = products.compare_products(PROFILE, GOAL, analysis(330_000))

    assert result.candidates == []
    assert result.recommended_product_code is None
    assert "60만 원" in result.recommendation_reason
