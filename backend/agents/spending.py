"""1. 지출 분석 에이전트.

계산은 SQL(도구 함수)이 하고, Gemini 는 "새는 돈 TOP 3 와 줄이면 아낄 수 있는 금액"을 설명만 한다.
Gemini 는 숫자 대신 자리표시자({saving} 등)로 문장을 쓰고, 코드가 계산값을 채운다.
"""

import json
import logging
import re

from pydantic import Field

from agents import tools
from agents.llm import LLMError, generate_json
from agents.narration import NarrationError, check_template, render, times, won
from agents.schemas import (
    TOP_LEAKS,
    Contract,
    Leak,
    LeakType,
    SpendingAnalysis,
    SpendingSummary,
    UserProfile,
)

logger = logging.getLogger(__name__)

LEAK_FIELDS = {"amount", "count", "saving", "yearly_saving"}
SUMMARY_FIELDS = {
    "months",
    "income",
    "spending",
    "capacity",
    "top_saving",
    "top_yearly",
    "new_capacity",
    "top_count",
}
# 새는 돈 개수는 Gemini 가 쓰지 않고 코드가 넣는다 (새는 돈이 둘인데 '세 가지'로 쓰던 문제)
COUNT_WORDS = {1: "한 가지", 2: "두 가지", 3: "세 가지", 4: "네 가지", 5: "다섯 가지"}
_WRITTEN_COUNT = re.compile(r"(?:한|두|세|네|다섯)\s*가지|(?:하나|둘|셋|넷)만|TOP")
MAX_ATTEMPTS = 2

LEAK_LABELS = {
    LeakType.SUBSCRIPTION: "구독",
    LeakType.DELIVERY: "심야(밤늦게~새벽) 배달",
    LeakType.LATE_NIGHT: "심야(밤늦게~새벽) 쇼핑",
    LeakType.IMPULSE: "충동구매",
    LeakType.SMALL_FREQUENT: "잦은 소액 결제",
    LeakType.TRANSPORT: "육지 왕복 항공권",
    LeakType.OTHER: "기타",
}
DEFAULT_TIPS = {
    LeakType.SUBSCRIPTION: "겹치는 구독은 하나만 남기고 해지해 보세요.",
    LeakType.DELIVERY: "늦은 밤 배달 대신 장보기로 미리 먹을거리를 준비해 보세요.",
    LeakType.LATE_NIGHT: "밤에는 장바구니에만 담고 다음 날 다시 보고 결제해 보세요.",
    LeakType.SMALL_FREQUENT: "주간 용돈을 정해 체크카드에만 넣어 두고 써 보세요.",
    LeakType.TRANSPORT: "항공사 제주도민 할인이나 특가 알림으로 미리 예약해 보세요.",
}

SYSTEM = """너는 제주 청년의 지출을 설명하는 머니 코치다.
- 계산은 이미 끝났다. 너는 주어진 사실만으로 설명 문장을 쓴다.
- 숫자(0~9)를 절대 쓰지 마라. 금액·횟수·기간은 반드시 {saving} 같은 자리표시자로만 쓴다.
  숫자는 화면에 아라비아 숫자(예: 3개월)로 나가므로, '삼개월'·'십이 개월'·'오만 원'처럼
  한글로 풀어 쓰지 말고 자리표시자를 쓴다. 자리표시자 뒤 조사(을/를, 이/가)는 코드가 맞춘다.
  시간대도 '밤늦게'처럼 숫자 없이 쓴다.
  새는 돈 개수도 직접 쓰지 말고 {top_count} 자리표시자로 쓴다 (예: '새는 돈 {top_count}를 줄이면').
  'TOP 3'·'세 가지'처럼 개수를 직접 쓰지 않는다.
- 주어진 자리표시자 이름만 쓴다. 다른 중괄호는 쓰지 마라.
- 존댓말, 짧고 구체적으로. 비난하지 말고 바꿀 수 있는 행동을 제안한다.
- 투자 권유나 특정 금융상품 추천은 하지 않는다."""


INPUT_NOTE = """

이 사용자는 거래 내역 대신 항목별 한 달 지출을 직접 입력했다.
- 기간은 '최근 몇 개월'이 아니라 {months} 자리표시자(입력한 한 달 지출)로 쓴다.
- 새는 돈 TOP 의 항목은 새는 돈이 아니라, 목표 기간 안에 모으려고 줄여 볼 지출이다.
  '새는 돈'이라는 말을 쓰지 말고 '줄여 볼 지출'이라고 쓴다.
- 심야·충동 같은 소비 습관은 모르므로 짐작하지 않는다."""


class LeakNote(Contract):
    rank: int = Field(ge=1, le=TOP_LEAKS, description="새는 돈 순위")
    explanation: str = Field(description="왜 새는 돈인지 1~2문장 (자리표시자 사용)")
    tip: str = Field(description="줄이는 구체적인 방법과 아낄 수 있는 금액 {saving} 1문장")


class SpendingNarrative(Contract):
    headline: str = Field(description="한 달 수입·지출·저축 여력 요약 1문장")
    leak_notes: list[LeakNote] = Field(description="새는 돈 순위마다 하나씩")
    closing: str = Field(
        description="새는 돈 {top_count}를 줄이면 아낄 금액 {top_saving} 과 응원 1~2문장"
    )


def analyze_spending(profile: UserProfile, months: int = tools.DEFAULT_MONTHS) -> SpendingAnalysis:
    """최근 months 개월 지출을 분석하고 새는 돈 TOP 3 를 설명한다."""
    summary = tools.get_monthly_spending(profile.user_id, months)
    leaks = tools.find_leaks(profile.user_id, months)
    return explain(profile, summary, leaks)


def explain(
    profile: UserProfile,
    summary: SpendingSummary,
    leaks: list[Leak],
    *,
    from_input: bool = False,
) -> SpendingAnalysis:
    """계산된 요약·새는 돈에 설명 문장을 붙인다. Gemini 가 실패하면 템플릿 문장을 쓴다.

    from_input: 거래 내역이 아니라 사용자가 입력한 항목별 한 달 지출이다. 기간은 '입력한 한 달'이고,
    leaks 는 새는 돈이 아니라 목표를 위해 줄여 볼 지출(statement.suggest_cuts)이다.
    """
    top = leaks[:TOP_LEAKS]
    if not top:  # 새는 돈이 없으면(항목별 직접 입력 등) 설명할 것이 수입·지출뿐이라 템플릿 문장
        return numbers_only(summary, leaks, from_input=from_input)
    summary_values = _summary_values(summary, top, from_input=from_input)
    leak_values = [_leak_values(leak) for leak in top]

    narrative = _narrate(profile, summary, top, summary_values, leak_values, from_input=from_input)
    if narrative is None:
        return numbers_only(summary, leaks, from_input=from_input)
    text = " ".join(render(t, summary_values) for t in (narrative.headline, narrative.closing))
    notes = {
        n.rank: (
            render(n.explanation, leak_values[n.rank - 1]),
            render(n.tip, leak_values[n.rank - 1]),
        )
        for n in narrative.leak_notes
    }
    return _analysis(summary, leaks, notes, text, ai_explained=True)


def numbers_only(
    summary: SpendingSummary, leaks: list[Leak], *, from_input: bool = False
) -> SpendingAnalysis:
    """Gemini 없이 숫자와 템플릿 문장만으로 분석 결과를 만든다.

    상품 비교·플래너는 숫자만 쓰므로, 오케스트레이터는 이것을 먼저 만들어
    다음 단계를 바로 시작하고 설명 문장(explain)은 병렬로 붙인다.
    """
    top = leaks[:TOP_LEAKS]
    notes = {
        i + 1: (leak.reason, DEFAULT_TIPS.get(leak.leak_type, "")) for i, leak in enumerate(top)
    }
    if not top:
        text = _no_leak_summary(summary)
    elif from_input:
        text = _input_summary(_summary_values(summary, top, from_input=True))
    else:
        text = _fallback_summary(_summary_values(summary, top))
    return _analysis(summary, leaks, notes, text, ai_explained=False)


def _analysis(
    summary: SpendingSummary,
    leaks: list[Leak],
    notes: dict[int, tuple[str, str]],
    text: str,
    *,
    ai_explained: bool,
) -> SpendingAnalysis:
    explained = [
        leak.model_copy(update={"reason": notes[i + 1][0], "tip": notes[i + 1][1]})
        if i + 1 in notes
        else leak
        for i, leak in enumerate(leaks)
    ]
    return SpendingAnalysis(
        user_id=summary.user_id,
        period_start=summary.period_start,
        period_end=summary.period_end,
        monthly_income=summary.monthly_income,
        monthly_spending=summary.monthly_spending,
        savings_capacity=summary.savings_capacity,
        category_breakdown=summary.categories,
        monthly_card_spending=summary.monthly_card_spending,
        auto_debit_count=summary.auto_debit_count,
        leaks=explained,
        summary=text,
        ai_explained=ai_explained,
    )


def _narrate(
    profile: UserProfile,
    summary: SpendingSummary,
    top: list[Leak],
    summary_values: dict[str, str],
    leak_values: list[dict[str, str]],
    *,
    from_input: bool = False,
) -> SpendingNarrative | None:
    prompt = _prompt(profile, summary, top, summary_values, leak_values)
    if from_input:
        prompt += INPUT_NOTE
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            # SQL 이 이미 계산한 숫자를 설명하는 일이라 빠른 모델로 충분하다
            narrative = generate_json(prompt, SpendingNarrative, system=SYSTEM, light=True)
            _validate(narrative, len(top), from_input=from_input)
            return narrative
        except (LLMError, NarrationError) as exc:
            logger.warning("지출 설명 생성 실패 (%d/%d): %s", attempt, MAX_ATTEMPTS, exc)
            if isinstance(exc, NarrationError):
                prompt += (
                    f"\n\n이전 답변이 규칙을 어겼다: {exc}\n숫자 없이 자리표시자만 써서 다시 써라."
                )
    return None


def _validate(narrative: SpendingNarrative, top_count: int, *, from_input: bool = False) -> None:
    texts = (narrative.headline, narrative.closing, *(n.explanation for n in narrative.leak_notes))
    if from_input and any("새는 돈" in text for text in texts):
        raise NarrationError("입력한 지출이라 '새는 돈'이 아니라 '줄여 볼 지출'로 쓰세요")
    if sorted(n.rank for n in narrative.leak_notes) != list(range(1, top_count + 1)):
        raise NarrationError(f"leak_notes 순위는 1~{top_count} 가 하나씩 있어야 합니다")
    check_template(narrative.headline, SUMMARY_FIELDS)
    check_template(narrative.closing, SUMMARY_FIELDS, required={"top_saving", "top_count"})
    for text in (narrative.headline, narrative.closing):
        if _WRITTEN_COUNT.search(text):
            raise NarrationError("새는 돈 개수를 직접 썼습니다. {top_count} 자리표시자로 쓰세요")
    for note in narrative.leak_notes:
        check_template(note.explanation, LEAK_FIELDS)
        check_template(note.tip, LEAK_FIELDS, required={"saving"})


def _prompt(
    profile: UserProfile,
    summary: SpendingSummary,
    top: list[Leak],
    summary_values: dict[str, str],
    leak_values: list[dict[str, str]],
) -> str:
    facts = {
        "사용자": {
            "별명": profile.nickname,
            "거주지": profile.region,
            "직업": profile.job,
            "주거": profile.housing_type,
            "자가용": profile.has_car,
        },
        "지출이 큰 카테고리": [c.category for c in summary.categories[:5]],
        "요약 자리표시자 (headline·closing 에서만 사용)": {
            f"{{{k}}}": v for k, v in summary_values.items()
        },
        "새는 돈 TOP": [
            {
                "rank": i + 1,
                "종류": LEAK_LABELS[leak.leak_type],
                "카테고리": leak.category,
                "세부": leak.subcategory,
                **({"구독 서비스": _subscription_names(leak)} if _subscription_names(leak) else {}),
                "자리표시자 (이 순위의 explanation·tip 에서만 사용)": {
                    f"{{{k}}}": v for k, v in values.items()
                },
            }
            for i, (leak, values) in enumerate(zip(top, leak_values, strict=True))
        ],
    }
    return (
        "아래 계산 결과로 지출 분석 설명을 써라.\n"
        "자리표시자 옆의 값은 이해를 돕기 위한 것이다.\n"
        "문장에는 값이 아니라 자리표시자를 그대로 써라.\n"
        "{saving} 은 줄이면 매달 아낄 수 있는 금액, {yearly_saving} 은 그 1년치다.\n\n"
        + json.dumps(facts, ensure_ascii=False, indent=2)
    )


def _summary_values(
    summary: SpendingSummary, top: list[Leak], *, from_input: bool = False
) -> dict[str, str]:
    top_saving = sum(leak.reducible_amount for leak in top)
    return {
        "months": "입력한 한 달 지출" if from_input else f"최근 {summary.months}개월",
        "income": won(summary.monthly_income),
        "spending": won(summary.monthly_spending),
        "capacity": won(summary.savings_capacity),
        "top_saving": won(top_saving),
        "top_yearly": won(top_saving * 12),
        "new_capacity": won(summary.savings_capacity + top_saving),
        "top_count": COUNT_WORDS.get(len(top), f"{len(top)}가지"),
    }


def _leak_values(leak: Leak) -> dict[str, str]:
    return {
        "amount": won(leak.monthly_amount),
        "count": times(leak.monthly_count),
        "saving": won(leak.reducible_amount),
        "yearly_saving": won(leak.reducible_amount * 12),
    }


def _subscription_names(leak: Leak) -> str | None:
    """구독 이유 문장의 괄호 안 서비스 이름 (숫자가 섞인 문구는 넘기지 않는다)."""
    if leak.leak_type != LeakType.SUBSCRIPTION or "(" not in leak.reason:
        return None
    names = leak.reason[leak.reason.index("(") + 1 : leak.reason.index(")")]
    return None if any(ch.isdigit() for ch in names) else names


def _input_summary(values: dict[str, str]) -> str:
    """항목별 입력: 목표를 위해 줄여 볼 지출이 있을 때."""
    return (
        f"{values['months']}로 보면 매달 {values['income']}을 벌고 {values['spending']}을 써요. "
        f"줄여 볼 지출 {values['top_count']}에서 매달 {values['top_saving']}을 아끼면 "
        f"1년이면 {values['top_yearly']}을 더 모을 수 있어요."
    )


def _fallback_summary(values: dict[str, str]) -> str:
    return (
        f"{values['months']} 평균 매달 {values['income']}을 벌고 {values['spending']}을 썼어요. "
        f"새는 돈 {values['top_count']}만 줄여도 매달 {values['top_saving']}, "
        f"1년이면 {values['top_yearly']}을 더 모을 수 있어요."
    )


def assumed_summary(summary: SpendingSummary, assumption: str) -> str:
    """지출 정보 없이 저축 여력을 가정했을 때 (쓴 돈을 모르니 '썼다'고 하지 않는다)."""
    basis = assumption.removesuffix(" (가정)").replace(
        "월 소득", f"월 소득 {won(summary.monthly_income)}", 1
    )
    return (
        f"지출 정보가 없어 {basis}인 {won(max(0, summary.savings_capacity))}을 "
        "저축 여력으로 가정했어요. 거래 내역을 올리면 실제 지출로 다시 계산해요."
    )


def _no_leak_summary(summary: SpendingSummary) -> str:
    """새는 돈을 찾지 않았을 때 (거래 내역 없이 항목별 지출만 넣은 경우)."""
    head = f"매달 {won(summary.monthly_income)}을 벌고 {won(summary.monthly_spending)}을 써서"
    if summary.savings_capacity < 0:
        return f"{head} {won(-summary.savings_capacity)}이 모자라요."
    return f"{head} {won(summary.savings_capacity)}이 남아요."
