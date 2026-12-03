"""지출 분석 에이전트 테스트. Gemini(generate_json)와 BigQuery 도구는 mock 한다."""

from datetime import date
from unittest.mock import patch

import pytest

from agents import spending
from agents.llm import LLMError
from agents.narration import won
from agents.schemas import CategorySpending, Leak, LeakType, SpendingSummary, UserProfile
from agents.spending import LeakNote, SpendingNarrative

PROFILE = UserProfile(
    user_id="u001",
    nickname="하늘",
    age=26,
    region="제주시 노형동",
    job="IT 스타트업 신입 개발자",
    employment_type="정규직",
    monthly_net_income=2_300_000,
    pay_day=25,
    housing_type="원룸 월세",
    monthly_rent=450_000,
    has_car=True,
)
SUMMARY = SpendingSummary(
    user_id="u001",
    period_start=date(2026, 9, 1),
    period_end=date(2026, 11, 30),
    months=3,
    monthly_income=2_300_000,
    monthly_spending=1_970_000,
    savings_capacity=330_000,
    categories=[
        CategorySpending(category="식비", monthly_amount=1_520_000, share=0.7716),
        CategorySpending(category="주거", monthly_amount=450_000, share=0.2284),
    ],
)


def leak(leak_type, amount, reducible, reason="규칙 문장", subcategory=None):
    return Leak(
        leak_type=leak_type,
        category="식비",
        subcategory=subcategory,
        monthly_amount=amount,
        monthly_count=14,
        reducible_amount=reducible,
        reason=reason,
    )


LEAKS = [
    leak(LeakType.DELIVERY, 335_000, 167_000, "배달 규칙 문장"),
    leak(LeakType.LATE_NIGHT, 167_000, 83_000),
    leak(LeakType.SMALL_FREQUENT, 70_000, 21_000),
    leak(LeakType.SUBSCRIPTION, 31_900, 14_900, "구독 규칙 문장 (넷플릭스, 유튜브 프리미엄)"),
]

GOOD = SpendingNarrative(
    headline="{months} 평균 {income}을 벌고 {spending}을 썼어요.",
    leak_notes=[
        LeakNote(rank=r, explanation="한 달 {count}, {amount}이 나가요.", tip="줄이면 {saving}")
        for r in (1, 2, 3)
    ],
    closing="새는 돈 {top_count}만 줄여도 매달 {top_saving}, 일 년이면 {top_yearly}이에요.",
)


GOOD_TWO = GOOD.model_copy(update={"leak_notes": [n for n in GOOD.leak_notes if n.rank <= 2]})


def run(*responses):
    with patch.object(spending, "generate_json", side_effect=list(responses)) as llm:
        result = spending.explain(PROFILE, SUMMARY, LEAKS)
    return result, llm


def test_숫자는_코드가_계산한_값으로_채운다():
    result, llm = run(GOOD)

    assert llm.call_count == 1
    assert result.ai_explained is True
    assert result.summary == (
        "최근 3개월 평균 230만 원을 벌고 197만 원을 썼어요. "
        "새는 돈 세 가지만 줄여도 매달 27만 1,000원, 1년이면 325만 2,000원이에요."
    )
    assert result.leaks[0].reason == "한 달 14회, 33만 5,000원이 나가요."
    assert result.leaks[0].tip == "줄이면 16만 7,000원"
    assert result.savings_capacity == 330_000
    assert result.category_breakdown == SUMMARY.categories


def test_TOP_3_만_설명하고_나머지는_규칙_문장을_유지한다():
    result, _ = run(GOOD)

    assert [leak.reason for leak in result.leaks[3:]] == [LEAKS[3].reason]
    assert result.top_reducible_total == 167_000 + 83_000 + 21_000


@pytest.mark.parametrize(
    "closing",
    [
        "새는 돈 세 가지를 줄이면 {top_saving}을 아껴요.",  # 피드백: 바다는 둘인데 '세 가지'
        "TOP 삼만 줄여도 {top_saving}이에요.",
        "셋만 줄여도 {top_saving}이에요.",
    ],
)
def test_새는_돈_개수를_직접_쓰면_다시_쓰게_한다(closing):
    bad = GOOD.model_copy(update={"closing": closing})
    result, llm = run(bad, GOOD)

    assert llm.call_count == 2
    assert "{top_count}" in llm.call_args_list[1].args[0]
    assert "새는 돈 세 가지만" in result.summary


def test_새는_돈이_둘이면_두_가지로_쓴다():
    with patch.object(spending, "generate_json", side_effect=[GOOD_TWO]):
        result = spending.explain(PROFILE, SUMMARY, LEAKS[:2])
    assert "새는 돈 두 가지만 줄여도" in result.summary
    # Gemini 가 실패해도 대체 문장이 실제 개수를 쓴다
    with patch.object(spending, "generate_json", side_effect=LLMError("x")):
        fallback = spending.explain(PROFILE, SUMMARY, LEAKS[:2])
    assert "새는 돈 두 가지만 줄여도" in fallback.summary
    assert "TOP" not in fallback.summary


def test_숫자를_직접_쓰면_규칙을_알려주고_다시_쓰게_한다():
    bad = GOOD.model_copy(update={"headline": "매달 230만 원을 벌어요."})

    result, llm = run(bad, GOOD)

    assert llm.call_count == 2
    retry_prompt = llm.call_args_list[1].args[0]
    assert "규칙을 어겼다" in retry_prompt
    assert result.summary.startswith("최근 3개월 평균")


def test_두_번_모두_실패하면_템플릿_문장을_쓴다():
    bad = GOOD.model_copy(update={"closing": "매달 27만 원 아껴요."})

    result, llm = run(bad, bad)

    assert llm.call_count == 2
    assert "27만 1,000원" in result.summary  # 템플릿도 코드 계산값을 쓴다
    assert result.leaks[0].reason == "배달 규칙 문장"
    assert result.leaks[0].tip == spending.DEFAULT_TIPS[LeakType.DELIVERY]


def test_Gemini_호출이_실패해도_분석_결과는_나온다():
    result, _ = run(LLMError("down"), LLMError("down"))

    assert result.ai_explained is False
    assert result.monthly_income == 2_300_000
    assert result.summary


@pytest.mark.parametrize(
    "update",
    [
        {"leak_notes": GOOD.leak_notes[:2]},  # 순위 누락
        {"leak_notes": [n.model_copy(update={"tip": "줄여 보세요"}) for n in GOOD.leak_notes]},
        {"closing": "응원합니다."},  # 아낄 금액 {top_saving} 누락
    ],
)
def test_필수_내용이_빠진_설명은_쓰지_않는다(update):
    bad = GOOD.model_copy(update=update)

    result, llm = run(bad, bad)

    assert llm.call_count == 2
    assert result.leaks[0].reason == "배달 규칙 문장"


def test_프롬프트에는_자리표시자와_중복_구독_서비스_이름을_넘긴다():
    _, llm = run(GOOD)

    prompt = llm.call_args.args[0]
    assert "{top_saving}" in prompt
    assert "{saving}" in prompt
    assert '"rank": 3' in prompt
    assert "넷플릭스" not in prompt  # 4위 구독은 TOP 3 밖


def test_새는_돈이_없으면_Gemini_없이_수입_지출만_요약한다():
    with patch.object(spending, "generate_json") as llm:
        result = spending.explain(PROFILE, SUMMARY, [])

    llm.assert_not_called()
    assert result.leaks == []
    assert not result.ai_explained
    assert "새는 돈" not in result.summary
    assert result.summary.startswith(f"매달 {won(SUMMARY.monthly_income)}을 벌고")


def test_새는_돈이_없고_적자면_모자란_금액을_쓴다():
    short = SUMMARY.model_copy(
        update={"monthly_income": SUMMARY.monthly_spending - 100_000, "savings_capacity": -100_000}
    )
    result = spending.numbers_only(short, [])
    assert result.summary.endswith("10만 원이 모자라요.")


def test_analyze_spending_은_도구로_계산한_값을_쓴다():
    with (
        patch.object(spending.tools, "get_monthly_spending", return_value=SUMMARY) as get_spending,
        patch.object(spending.tools, "find_leaks", return_value=LEAKS) as find_leaks,
        patch.object(spending, "generate_json", return_value=GOOD),
    ):
        result = spending.analyze_spending(PROFILE, months=3)

    get_spending.assert_called_once_with("u001", 3)
    find_leaks.assert_called_once_with("u001", 3)
    assert result.leaks[0].reducible_amount == 167_000


# ---------------------------------------------------------------------------
# 항목별 입력 (거래 내역 아님): 기간은 '입력한 한 달', 항목은 '줄여 볼 지출'
# ---------------------------------------------------------------------------

INPUT_GOOD = GOOD.model_copy(
    update={"closing": "줄여 볼 지출 {top_count}에서 매달 {top_saving}을 아낄 수 있어요."}
)


def test_항목별_입력이면_입력한_한_달_기준이라고_Gemini_에게_알린다():
    with patch.object(spending, "generate_json", return_value=INPUT_GOOD) as llm:
        result = spending.explain(PROFILE, SUMMARY, LEAKS, from_input=True)

    prompt = llm.call_args.args[0]
    assert "항목별 한 달 지출을 직접 입력했다" in prompt
    assert result.summary.startswith("입력한 한 달 지출 평균")
    assert "최근" not in result.summary


def test_항목별_입력인데_새는_돈이라고_쓰면_다시_쓰게_하고_그래도_쓰면_템플릿():
    with patch.object(spending, "generate_json", side_effect=[GOOD, GOOD]) as llm:
        result = spending.explain(PROFILE, SUMMARY, LEAKS, from_input=True)

    assert llm.call_count == 2
    assert "'새는 돈'이 아니라" in llm.call_args.args[0]  # 다시 쓰라는 지적
    assert not result.ai_explained
    assert result.summary.startswith("입력한 한 달 지출로 보면")
    assert "새는 돈" not in result.summary
    assert "줄여 볼 지출 세 가지에서" in result.summary
