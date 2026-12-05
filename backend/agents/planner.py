"""4. 플래너 에이전트: 지출 분석·상품 비교(·혜택 탐색) 결과로 "이번 달 실행 계획"을 만든다.

- 코드가 정한다: 월 목표 저축액, 행동 목록과 순서, 행동별 월 효과,
  목표 시점 예상 금액, 목표까지 개월.
  순서는 '먼저 저축'이다. 월급날 적금 자동이체 → 혜택 신청 → 새는 돈 줄이기(아끼는 금액 큰 순).
- Gemini 가 쓴다: 행동 제목·설명과 계획 요약 (숫자는 자리표시자).
"""

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import date

from pydantic import Field

from agents import reminders, whatif
from agents.calculator import after_tax, savings_interest
from agents.llm import LLMError, generate_json
from agents.narration import (
    NarrationError,
    check_template,
    percent,
    product_label,
    render,
    times,
    won,
)
from agents.products import SAVING_TERMS
from agents.schemas import (
    ActionType,
    Benefit,
    BenefitSearchResult,
    BenefitType,
    Contract,
    Eligibility,
    HousingLoanOption,
    Leak,
    LocalCurrencySaving,
    PlanAction,
    PlannerInput,
    PolicySavingsOption,
    ProductCandidate,
    ProductComparison,
    SavingsGoal,
    SavingsPlan,
    SpendingAnalysis,
    monthly_gain,
)
from agents.spending import LEAK_LABELS

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 2
# 문장 요청 하나의 한도. 보통 3~8초인데 가끔 Gemini 응답이 15~20초씩 늦는다.
# 끊고 한 번 더 요청하면(MAX_ATTEMPTS) 늦은 응답을 기다리는 것보다 빠르다.
# 8초는 행동이 많은 계획(은별)에서 정상 응답도 끊겨 10초로 둔다
# (두 번 다 넘겨도 플래너 한도 25초 안)
NARRATION_TIMEOUT_MS = 10_000
MAX_MONTHS = 120
SUMMARY_REQUIRED = {"target", "projected"}

# 항목별 지출 입력(거래 내역 없음): 줄일 곳은 새는 돈이 아니다 (statement.suggest_cuts)
INPUT_NOTE = """

이 사용자는 거래 내역 대신 항목별 한 달 지출을 직접 입력했거나, 지출 정보 없이 저축 여력을 가정했다.
- '새는 돈'이라는 말을 쓰지 않는다. '지출 줄이기', '줄일 곳'으로 쓴다
  (예: '식비·쇼핑에서 줄일 곳을 줄이면', '지출을 조금 줄이면').
- 심야·충동 같은 소비 습관은 모르므로 짐작하지 않는다."""

SYSTEM = """너는 제주 청년의 '이번 달 실행 계획'을 쓰는 머니 코치다.
- 행동 목록과 숫자는 이미 정해졌다. 각 행동의 제목(title, 짧게)과 설명(detail, 1~2문장),
  계획 요약(summary, 2~3문장)만 쓴다.
- 숫자(0~9)를 절대 쓰지 말고, 행동마다 주어진 자리표시자만 쓴다.
  숫자는 화면에 아라비아 숫자(예: 3개월)로 나가므로, '삼개월'·'십이 개월'·'오만 원'처럼
  한글로 풀어 쓰지 말고 자리표시자를 쓴다. 자리표시자 뒤 조사(을/를, 이/가)는 코드가 맞춘다.
  '1회', '한 번에 1만 원'처럼 작은 수도 숫자로 쓰지 않는다 ('한 번', '소액'처럼 쓴다).
- 이번 달에 바로 할 수 있게 구체적으로 쓴다 (언제, 무엇을, 어떻게).
- 목표를 못 이루면 숨기지 말고 부족한 금액과 걸리는 기간을 알려 준다.
- 자격이 needs_check 인 혜택 행동은 '자격을 확인하고'처럼 확인이 필요하다고 꼭 밝히고,
  금액은 '자격이 되면 매달 {value}'처럼 조건부로 쓴다 (확정된 돈처럼 쓰지 않는다).
- {months_to_goal} 은 지금부터 목표까지 걸리는 전체 기간이다.
  '총 {months_to_goal}이 걸려요'처럼 쓴다.
- 모이는 금액·만기 금액은 '모일 것으로 예상돼요'처럼 예상으로 쓴다
  (금리가 우대 조건에 따라 달라진다).
  '손에 쥔다', '확실히', '반드시' 같은 확정 표현은 쓰지 않는다.
- {own_amount} 자리표시자가 있으면 이 계획은 전세 보증금 {house_goal} 중 {loan_amount}을
  {loan_name}로 빌리고, 직접 모을 {own_amount}을 모으는 계획이다. 요약 첫 문장에서 그렇게 밝히고
  (예: "보증금 {house_goal} 중 {loan_amount}은 {loan_name}로 마련하고, 직접 모을 {own_amount}은
  …"), 대출 없이 적금만 하면 {months_without_loan}이 걸린다는 비교를 덧붙인다.
  대출은 갚아야 하는 돈이므로 '지원금'·'받는다'로 쓰지 않는다.
- 사용자는 이미 일하며 매달 월급을 받는다. '첫 월급'처럼 처음 월급을 받는 것처럼 쓰지 않는다.
- 상품 이름({product})에 은행 이름이 들어 있으면 '{bank}에서 {product}'처럼
  은행을 두 번 쓰지 않는다.
- 투자 권유나 수익 보장 표현은 쓰지 않는다."""


class ActionText(Contract):
    order: int = Field(ge=1)
    title: str = Field(description="행동 제목 (짧게, 자리표시자 사용 가능)")
    detail: str = Field(description="구체적인 실행 방법 1~2문장 (자리표시자 사용)")


class PlanNarrative(Contract):
    actions: list[ActionText] = Field(description="행동 순서마다 하나씩")
    summary: str = Field(description="계획 요약 2~3문장. {target}·{projected} 필수")


@dataclass
class _Draft:
    """코드가 정한 행동 하나 (문장은 Gemini 나 템플릿이 채운다)."""

    action_type: ActionType
    monthly_impact: int
    ref_id: str | None
    values: dict[str, str]
    required: set[str]
    fallback_title: str
    fallback_detail: str
    facts: dict[str, str] = field(default_factory=dict)
    conditional: bool = False  # 자격 확인 전 혜택: 화면에 '자격 충족 시', 합계에 넣지 않음
    basis: str = ""  # 금액의 근거 (코드가 만든 한 줄, 화면의 '근거')


# summary 자리표시자의 뜻 (값과 함께 Gemini 에 준다).
# 특히 months_to_goal 은 '추가'가 아니라 '전체' 기간
SUMMARY_MEANINGS = {
    "goal": "사용자가 정한 목표",
    "goal_amount": "목표 금액",
    "goal_months": "목표 기간",
    "target": "매달 모을 금액",
    "projected": "목표 기간이 끝났을 때 모이는 금액",
    "shortfall": "목표 금액까지 모자라는 금액",
    "months_to_goal": "지금부터 목표 금액에 닿기까지 걸리는 전체 기간 ('더 걸린다'고 쓰지 않는다)",
    "cut_total": "새는 돈을 줄여 아끼는 월 금액 합계",
    "house_goal": "원래 목표인 전세 보증금 전체",
    "months_without_loan": "대출 없이 적금만으로 보증금 전체까지 걸리는 기간",
    "loan_name": "보증금 일부를 빌릴 수 있는 대출·보증 (자격 확인됨, 심사 필요)",
    "loan_amount": "대출로 마련한다고 본 금액 (갚아야 하는 돈)",
    "own_amount": "대출을 쓰면 직접 모아야 할 금액",
}
# '{months_to_goal}이 더 걸린다'처럼 전체 기간을 추가 기간으로 쓰면 거부한다
MONTHS_AS_EXTRA = re.compile(r"\{months_to_goal\}[^.!?\n]{0,8}더|더[^.!?\n]{0,4}\{months_to_goal\}")


# 페르소나는 모두 이미 일하고 있다. '첫 월급'은 사실과 다르다 (바다: 인턴으로 근무 중)
FIRST_SALARY = re.compile(r"첫\s*(?:월급|급여)")


# 탐나는전 결제 행동의 ref_id (가드레일 REF_EXISTS 가 spending.local_currency 로 확인)
LOCAL_CURRENCY_REF = "tamnajeon"


def make_plan(inp: PlannerInput, *, use_llm: bool = True) -> SavingsPlan:
    """이번 달 실행 계획을 만든다. use_llm=False 면 Gemini 없이 템플릿 문장 (시간 초과 대체용)."""
    goal = inp.goal
    recommended = _recommended(inp)
    target = inp.products.monthly_deposit
    rate = recommended.expected_rate if recommended else 0.0
    rate_type = recommended.rate_type if recommended else None

    term = recommended.save_term_months if recommended else None
    projected = _saved(target, goal.months, rate, rate_type, term)
    months_to_goal = _months_to(goal.target_amount, target, rate, rate_type, term)
    loan = inp.housing_loan  # 있으면 goal·products 는 이미 '직접 모을 돈' 기준 (오케스트레이터)
    drafts = _drafts(inp, recommended, loan)

    summary_values = {
        "goal": goal.description,
        "goal_amount": won(goal.target_amount),
        "goal_months": f"{goal.months}개월",
        "target": won(target),
        "projected": won(projected),
        "shortfall": won(max(0, goal.target_amount - projected)),
        "months_to_goal": f"{months_to_goal}개월" if months_to_goal else f"{MAX_MONTHS}개월 넘게",
        "cut_total": won(
            sum(d.monthly_impact for d in drafts if d.action_type == ActionType.CUT_SPENDING)
        ),
    }
    if loan:
        summary_values |= {
            "house_goal": won(loan.house_goal.target_amount),
            "loan_name": loan.name,
            "loan_amount": won(loan.loan_amount),
            "own_amount": won(loan.own_amount),
            "months_without_loan": f"{loan.months_without_loan}개월"
            if loan.months_without_loan
            else f"{MAX_MONTHS}개월 넘게",
        }

    narrative = _narrate(inp, drafts, summary_values) if use_llm else None
    if narrative is None:
        texts = [(d.fallback_title, d.fallback_detail) for d in drafts]
        summary = _fallback_summary(summary_values, projected >= goal.target_amount, loan)
    else:
        by_order = {a.order: a for a in narrative.actions}
        texts = [
            (render(by_order[i + 1].title, d.values), render(by_order[i + 1].detail, d.values))
            for i, d in enumerate(drafts)
        ]
        summary = render(narrative.summary, summary_values)

    actions = [
        PlanAction(
            order=i + 1,
            action_type=d.action_type,
            title=title,
            detail=detail,
            monthly_impact=d.monthly_impact,
            ref_id=d.ref_id,
            conditional=d.conditional,
            basis=d.basis,
        )
        for i, (d, (title, detail)) in enumerate(zip(drafts, texts, strict=True))
    ]
    return SavingsPlan(
        user_id=inp.profile.user_id,
        goal=goal,
        monthly_saving_target=target,
        actions=actions,
        projected_amount=projected,
        achieves_goal=projected >= goal.target_amount,
        months_to_goal=months_to_goal,
        current_monthly_saving=inp.spending.savings_capacity,
        monthly_gain=monthly_gain(actions),
        # 비교 기준 '지금 속도': 새는 돈·적금 없이 지금 남는 돈만 모을 때 (이자 0)
        current_pace_months=_months_to(
            goal.target_amount, inp.spending.savings_capacity, 0.0, None
        ),
        summary=summary,
        ai_explained=narrative is not None,
        loan_option=loan,
        what_if=whatif.base_of(inp.spending, inp.products, goal, loan),
        calendar=reminders.events_of(inp, actions),
    )


# ---------------------------------------------------------------------------
# 계산
# ---------------------------------------------------------------------------


def _recommended(inp: PlannerInput) -> ProductCandidate | None:
    code = inp.products.recommended_product_code
    return next((c for c in inp.products.candidates if c.product_code == code), None)


def _saved(
    monthly: int,
    months: int,
    rate: float,
    rate_type: str | None,
    term: int | None = None,
    limit: int | None = None,
) -> int:
    """매달 monthly 원을 months 개월 넣었을 때 모이는 돈 (세후 이자 포함).

    이자는 term 개월짜리 적금의 만기를 채웠을 때 한 번만 받는다고 본다 (보수적 가정):
    만기 전에는 원금만, 만기 뒤에 더 모으는 돈은 이자 없이 원금만 센다.
    중도해지 이자와 재가입은 계산하지 않는다. term 이 없으면 months 개월짜리 적금으로 본다.
    limit(적금 월 한도)를 넘는 돈은 이자 없이 원금만 센다 ('만약에'에서 적금액을 올릴 때).
    """
    term = term or months
    deposit = monthly if limit is None else min(monthly, limit)
    interest = after_tax(savings_interest(deposit, term, rate, rate_type)) if months >= term else 0
    return monthly * months + interest


def _months_to(
    target: int,
    monthly: int,
    rate: float,
    rate_type: str | None,
    term: int | None = None,
    limit: int | None = None,
) -> int | None:
    """목표 금액까지 걸리는 개월. MAX_MONTHS 안에 못 닿으면 None."""
    if monthly <= 0:
        return None
    for n in range(1, MAX_MONTHS + 1):
        if _saved(monthly, n, rate, rate_type, term, limit) >= target:
            return n
    return None


def _matching_savings(benefit: Benefit) -> bool:
    """자격이 확인된 정부 매칭 저축 (월 금액이 원문에 없는 것만).

    금액이 있으면 일반 혜택 행동으로 넣는다.
    """
    return (
        benefit.eligibility == Eligibility.ELIGIBLE
        and benefit.benefit_type == BenefitType.ASSET_MATCHING
        and benefit.estimated_monthly_value <= 0
    )


# 보증금 목표에 쓰는 전월세 대출보증 (온통청년 원문에는 비율이 없다).
# 보도 기준 무주택 청년 특례 전세보증은 임차보증금의 90%(최대 2억 원)까지지만,
# 은행 대출 심사·기존 대출에 따라 줄 수 있어 80%로 보수적으로 계산한다.
HOUSING_GOAL_WORDS = ("전세", "보증금")
HOUSING_LOAN_RATIO = 80.0
HOUSING_LOAN_MAX_RATIO = 90.0
LOAN_UNIT = 10_000


def housing_loan_goal(
    goal: SavingsGoal,
    benefits: BenefitSearchResult,
    spending: SpendingAnalysis,
    possible: int,
    original: ProductComparison,
) -> tuple[SavingsGoal, HousingLoanOption] | None:
    """보증금 목표를 계획만으로 못 이루고 전세 대출보증 자격이 확인되면 대출보증 시나리오를 만든다.

    보증금의 HOUSING_LOAN_RATIO 를 대출로 보고, 나머지(직접 모을 돈)를 모을 수 있는 가장 짧은
    적금 기간을 새 목표 기간으로 한다 (원래 목표 기간 안일 때만). 돌려준 목표로 적금을 다시 비교하고
    계획을 만든다. possible: 매달 모을 수 있는 최대 금액 (저축 여력 + 새는 돈 절감).
    """
    if not any(w in goal.description for w in HOUSING_GOAL_WORDS):
        return None
    loan = next(
        (
            b
            for b in benefits.benefits
            if b.benefit_type == BenefitType.LOAN
            and b.eligibility == Eligibility.ELIGIBLE
            and ("전세" in b.name or "전월세" in b.name)
        ),
        None,
    )
    if loan is None or possible <= 0:
        return None
    best = next(
        (c for c in original.candidates if c.product_code == original.recommended_product_code),
        None,
    )
    rate = best.expected_rate if best else 0.0
    rate_type = best.rate_type if best else None
    term = best.save_term_months if best else None
    deposit = original.monthly_deposit
    if _saved(deposit, goal.months, rate, rate_type, term) >= goal.target_amount:
        return None  # 대출 없이도 목표를 이룬다

    loan_amount = int(goal.target_amount * HOUSING_LOAN_RATIO / 100) // LOAN_UNIT * LOAN_UNIT
    own = goal.target_amount - loan_amount
    need = -(-own // possible)  # 이자 없이 모을 수 있는 최대 금액으로 걸리는 개월 (올림)
    months = min((t for t in SAVING_TERMS if t >= need), default=None)
    if months is None or months > goal.months:
        return None
    option = HousingLoanOption(
        benefit_id=loan.benefit_id,
        name=loan.name,
        house_goal=goal,
        loan_ratio=HOUSING_LOAN_RATIO,
        loan_amount=loan_amount,
        own_amount=own,
        months_to_own=months,
        months_without_loan=_months_to(goal.target_amount, deposit, rate, rate_type, term),
        current_pace_without_loan=_months_to(
            goal.target_amount, spending.savings_capacity, 0.0, None
        ),
        notes=[
            f"보증금의 {HOUSING_LOAN_RATIO:g}%를 대출로 보고 계산했어요. 보도 기준 최대 "
            f"{HOUSING_LOAN_MAX_RATIO:g}%까지 보증하지만, "
            "실제 한도는 은행·보증기관 심사로 정해져요.",
            "대출은 갚아야 하는 돈이에요. 이자는 은행마다 달라 계산에 넣지 않았어요.",
        ],
    )
    own_goal = SavingsGoal(
        description=f"전세 보증금 중 직접 모을 돈 ({goal.description})",
        target_amount=own,
        months=months,
    )
    return own_goal, option


def _loan_draft(
    loan: HousingLoanOption, inp: PlannerInput, recommended: ProductCandidate | None
) -> _Draft:
    v = {
        "loan": loan.name,
        "target": won(loan.house_goal.target_amount),
        "ratio": f"{loan.loan_ratio:g}%",
        "loan_amount": won(loan.loan_amount),
        "own": won(loan.own_amount),
        "deposit": won(recommended.monthly_deposit) if recommended else won(0),
        "own_months": f"{loan.months_to_own}개월",
    }
    return _Draft(
        ActionType.APPLY_BENEFIT,
        0,
        loan.benefit_id,
        v,
        {"own", "own_months"},
        render("{loan}로 보증금 {loan_amount} 마련하기", v),
        render(
            "보증금 {target} 중 {ratio}인 {loan_amount}을 대출로 마련하고, 직접 모을 {own}은 "
            "앞의 적금으로 {own_months} 동안 모아요. 대출 한도와 금리는 은행 심사로 정해져요.",
            v,
        ),
        {
            "종류": "전월세 대출보증 활용 (자격 충족, 금융기관 심사 필요)",
            "꼭 쓸 점": "보증금 일부를 대출로 마련하면 직접 모을 돈이 {own} 으로 줄고 "
            "{own_months} 이면 모인다. 대출은 갚아야 하는 돈이고 이자가 붙는다. "
            "'받는다'·'지원금'처럼 공짜 돈으로 쓰지 않는다. 한도·금리는 심사로 정해진다고 쓴다",
        },
        basis=f"보증금 {v['target']}의 {v['ratio']} = 대출 {v['loan_amount']}, "
        f"나머지 {v['own']}을 직접 모아요 (대출 비율은 보수적으로 잡은 가정)",
    )


def _closed_ids(inp: PlannerInput) -> set[str]:
    """자격은 되지만 지금 신청 기간이 아닌 혜택 (application_note 가 붙은 것)."""
    return {b.benefit_id for b in inp.benefits.benefits if b.application_note}


def _matching_draft(benefit: Benefit, option: PolicySavingsOption | None) -> _Draft:
    """정부 매칭 저축 행동. 비교 결과가 있으면 '정부가 보태 줘서 얼마 더'를 숫자로 쓴다."""
    closed = benefit.application_note is not None
    title = (
        f"{benefit.name} 다음 모집 때 신청하기" if closed else f"{benefit.name}부터 가입 신청하기"
    )
    when = (
        "지금은 신청 기간이 아니다 (" + benefit.application_note + "). "
        "이번 달에 신청하라고 쓰지 말고, 이번 달 저축은 앞의 적금 행동대로 하고 "
        "다음 모집 공고가 나오면 신청하라고 쓴다"
        if closed
        else "지금 신청 기간이다. 일반 적금보다 먼저 신청하라고 쓴다"
    )
    if option is None or option.benefit_id != benefit.benefit_id or option.extra_amount <= 0:
        return _Draft(
            ActionType.APPLY_BENEFIT,
            0,
            benefit.benefit_id,
            {"benefit": benefit.name},
            set(),
            title,
            (
                "내가 넣는 돈에 정부가 기여금을 더해 주는 청년 적금이에요. "
                + (
                    "지금은 신청 기간이 아니니, 다음 모집 공고가 나오면 신청하세요."
                    if closed
                    else "소득 조건을 충족하는 것으로 보여, 일반 적금보다 먼저 가입을 알아보세요."
                )
            ),
            {
                "종류": "정부 매칭 저축",
                "신청 시기": when,
                "자격": "충족 (" + ", ".join(benefit.conditions) + ")",
                "금액": "기여금은 공고 기준이라 금액을 쓰지 않는다",
            },
        )
    v = {
        "benefit": benefit.name,
        "deposit": won(option.monthly_deposit),
        "term": f"{option.term_months}개월",
        "contribution": won(option.government_contribution),
        "maturity": won(option.maturity_amount),
        "product": product_label(option.compare_bank_name, option.compare_product_name),
        "compare_maturity": won(option.compare_maturity_amount),
        "extra": won(option.extra_amount),
    }
    compare = (
        f"매달 {v['deposit']}씩 {v['term']} 넣으면 정부 기여금 {v['contribution']}이 붙어 "
        f"{v['product']}보다 {v['extra']} 더 받을 것으로 예상돼요."
    )
    return _Draft(
        ActionType.APPLY_BENEFIT,
        0,
        benefit.benefit_id,
        v,
        {"extra"},
        title,
        (
            f"{compare} 지금은 신청 기간이 아니라 이번 달은 적금에 먼저 넣고, "
            "다음 모집 공고가 나오면 신청하세요."
            if closed
            else f"{compare} 일반 적금보다 먼저 신청하세요."
        ),
        {
            "종류": "정부 매칭 저축",
            "신청 시기": when,
            "꼭 쓸 점": "같은 돈을 같은 기간 넣을 때 정부 기여금 덕분에 일반 적금보다 "
            "{extra} 더 받을 것으로 예상된다 (만기를 채울 때만, 예상 금액)",
            "자격": "충족 (" + ", ".join(benefit.conditions) + ")",
        },
        basis=f"같은 월 {v['deposit']} × {v['term']}: 정부 기여금 {v['contribution']} 포함 만기 "
        f"{v['maturity']} vs {v['product']} {v['compare_maturity']}",
    )


def next_payday(pay_day: int, today: date | None = None) -> date:
    """오늘 이후 가장 가까운 급여일 (그 달에 없는 날이면 말일)."""
    today = today or date.today()
    year, month = today.year, today.month
    for _ in range(2):
        last = (date(year + month // 12, month % 12 + 1, 1) - date.resolution).day
        candidate = date(year, month, min(pay_day, last))
        if candidate >= today:
            return candidate
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return candidate


def _drafts(
    inp: PlannerInput,
    recommended: ProductCandidate | None,
    loan: HousingLoanOption | None = None,
) -> list[_Draft]:
    drafts: list[_Draft] = []
    payday = next_payday(inp.profile.pay_day)

    # 자격이 확인된 정부 매칭 저축(청년미래적금 등): 정부 기여금을 더한 수령액으로
    # 추천 적금과 비교한 결과(products.policy_option)를 함께 알린다.
    # - 지금 신청 기간이면 첫 행동 ("첫 적금은 정부가 보태 주는 상품부터")
    # - 신청 기간이 아니면 이번 달은 추천 적금에 넣고, 다음 모집 때 신청하라고 적금 행동 뒤에 둔다
    # 금액(monthly_impact)은 0 이다 (이번 달 납입액은 적금 행동에 이미 들어 있다).
    # 정부 매칭 저축은 보통 중복 가입이 안 되므로 하나만 (자격 판정 순서상 첫 번째)
    matching = [
        _matching_draft(b, inp.products.policy_option)
        for b in inp.benefits.benefits
        if _matching_savings(b)
    ][:1]
    open_now = bool(matching) and matching[0].ref_id not in _closed_ids(inp)
    if open_now:
        drafts += matching

    if recommended:
        v = {
            "bank": recommended.bank_name,
            "product": recommended.product_name,
            "deposit": won(recommended.monthly_deposit),
            "rate": percent(recommended.expected_rate),
            "term": f"{recommended.save_term_months}개월",
            "maturity": won(recommended.expected_maturity_amount),
            "payday": f"{payday.month}월 {payday.day}일",
        }
        drafts.append(
            _Draft(
                ActionType.OPEN_PRODUCT,
                recommended.monthly_deposit,
                recommended.product_code,
                v,
                {"deposit"},
                f"{v['payday']} 월급날에 {product_label(v['bank'], v['product'])} 자동이체 걸기",
                f"월급이 들어오면 {v['deposit']}이 먼저 적금으로 빠지게 하세요. "
                f"{v['term']} 뒤 {v['maturity']}을 받아요 ({v['rate']}).",
                {
                    "종류": "적금 가입",
                    "우대 조건": _met_conditions(recommended),
                    "급여일": "{payday} 는 매달 월급이 들어오는 날이다. 사용자는 이미 일하고 있다",
                },
                basis=_deposit_basis(inp, recommended),
            )
        )
    if loan:
        drafts.append(_loan_draft(loan, inp, recommended))
    if matching and not open_now:
        drafts += matching

    for benefit in inp.benefits.benefits:
        if benefit.eligibility == Eligibility.INELIGIBLE or benefit.estimated_monthly_value <= 0:
            continue
        if _matching_savings(benefit):
            continue
        v = {"benefit": benefit.name, "value": won(benefit.estimated_monthly_value)}
        needs_check = benefit.eligibility == Eligibility.NEEDS_CHECK
        drafts.append(
            _Draft(
                ActionType.APPLY_BENEFIT,
                benefit.estimated_monthly_value,
                benefit.benefit_id,
                v,
                {"value"},
                f"{benefit.name} 자격 확인하고 신청하기"
                if needs_check
                else f"{benefit.name} 신청하기",
                f"자격을 확인하고 신청하면, 자격이 될 때 매달 {v['value']}을 받을 수 있어요."
                if needs_check
                else f"신청하면 매달 {v['value']}을 받을 수 있어요.",
                {
                    "종류": "혜택 신청",
                    "자격": benefit.eligibility.value,
                    "금액 성격": "자격이 확인되면 받는 금액 (아직 확정 아님)"
                    if needs_check
                    else "자격 충족",
                },
                conditional=needs_check,
                basis=_benefit_basis(benefit),
            )
        )

    local = inp.spending.local_currency
    if local and local.monthly_saving > 0:
        v = {
            "eligible": won(local.eligible_monthly_spending),
            "saving": won(local.monthly_saving),
            "rate": f"{local.reward_rate * 100:g}%",
            "merchants": "연매출 10억 원 이하 가맹점",
        }
        drafts.append(
            _Draft(
                ActionType.USE_LOCAL_CURRENCY,
                local.monthly_saving,
                LOCAL_CURRENCY_REF,
                v,
                {"saving"},
                "외식·카페는 탐나는전으로 결제하기",
                (
                    f"식비·카페(월 {v['eligible']})를 동네 가맹점에서 탐나는전으로 결제하면 "
                    f"최대 매달 {v['saving']}을 포인트로 돌려받아요."
                    if local.estimated
                    else f"동네 식당·카페에서 쓰는 월 {v['eligible']}을 탐나는전으로 결제하면 "
                    f"{v['rate']}를 포인트로 돌려받아 매달 {v['saving']}을 아낄 수 있어요."
                ),
                {
                    "종류": "제주 지역화폐 결제",
                    **(
                        {
                            "추정": "거래 내역 없이 입력한 식비·카페 전부로 잡은 최대치다. "
                            "배달·대형마트는 적립이 안 되므로 '최대'라고 밝혀라"
                        }
                        if local.estimated
                        else {}
                    ),
                    "조건": "{merchants} 에서 결제한 금액에 {rate} 포인트 적립",
                    "표현": "캐시백·현금이 아니라 포인트 적립이다. "
                    "포인트는 가맹점에서 현금처럼 쓴다",
                    "정책": local.policy_note,
                },
                basis=_local_basis(local),
            )
        )

    for leak in inp.spending.top_leaks:
        if leak.reducible_amount <= 0:
            continue
        label = leak.title or LEAK_LABELS[leak.leak_type]
        v = {
            "amount": won(leak.monthly_amount),
            "count": times(leak.monthly_count),
            "saving": won(leak.reducible_amount),
            "yearly_saving": won(leak.reducible_amount * 12),
        }
        drafts.append(
            _Draft(
                ActionType.CUT_SPENDING,
                leak.reducible_amount,
                leak.leak_type.value,
                v,
                {"saving"},
                f"{label} 줄이기",
                f"{leak.tip or '이번 달부터 횟수를 정해 두고 지켜 보세요.'} "
                f"매달 {v['saving']}을 아낄 수 있어요.",
                {"종류": "지출 줄이기", "항목": label, "줄이는 방법(참고)": leak.tip},
                basis=_cut_basis(leak, label, from_input=not inp.spending.transactions_known),
            )
        )

    if not drafts:  # 계획은 행동이 하나 이상 있어야 한다
        drafts.append(
            _Draft(
                ActionType.CUT_SPENDING,
                0,
                None,
                {},
                set(),
                "한 달 지출 기록하기",
                "이번 달은 지출을 기록하며 줄일 곳을 찾아보세요.",
                {"종류": "지출 점검"},
            )
        )
    return drafts


# ---------------------------------------------------------------------------
# 근거 (화면의 '근거' 한 줄. 숫자는 모두 앞 단계 결과의 값이고 가드레일이 다시 확인한다)
# ---------------------------------------------------------------------------

LOCAL_ITEM_LABELS = {"커피": "카페"}


def _deposit_basis(inp: PlannerInput, c: ProductCandidate) -> str:
    """월 납입액을 어떻게 정했는지 + 금리·만기 (대출보증 시나리오처럼 납입액이 다르면 만기만)."""
    rate = f"{c.save_term_months}개월 {percent(c.expected_rate)} → 만기 예상 "
    rate += won(c.expected_maturity_amount)
    b = inp.products.deposit_basis
    if b is None or b.deposit != c.monthly_deposit:
        return f"월 {won(c.monthly_deposit)} × {rate}"
    possible = f"모을 수 있는 돈 월 {won(b.possible)}"
    if b.reducible:
        possible += f"(저축 여력 {won(max(0, b.savings_capacity))} + 줄일 돈 {won(b.reducible)})"
    if b.limited_by == "goal":
        head = f"목표에 필요한 월 {won(b.needed)}, {possible} 안이라 {won(b.deposit)}"
    else:
        head = (
            f"목표엔 월 {won(b.needed)}이 필요하지만 {possible}까지라 만 원 단위로 {won(b.deposit)}"
        )
    return f"{head} · {rate}"


def _benefit_basis(benefit: Benefit) -> str:
    text = f"{benefit.provider} 공고 기준 월 {won(benefit.estimated_monthly_value)} (월 환산 추정)"
    if benefit.eligibility == Eligibility.NEEDS_CHECK and benefit.unmet_conditions:
        text += " · 확인할 조건: " + ", ".join(benefit.unmet_conditions[:2])
    return text


def _local_basis(local: LocalCurrencySaving) -> str:
    items = " + ".join(
        f"{LOCAL_ITEM_LABELS.get(i.subcategory, i.subcategory)} {won(i.monthly_amount)}"
        for i in local.items
    )
    base = f"{items} = 월 {won(local.eligible_monthly_spending)}"
    if local.estimated:
        base = "입력한 " + base
    if local.eligible_monthly_spending > local.monthly_payment_cap:
        base += f" (결제 한도 {won(local.monthly_payment_cap)}까지)"
    text = f"{base} × {local.reward_rate * 100:g}% 포인트 적립"
    if local.reduced_by_cuts:
        text += f" · 줄이기와 겹치는 {won(local.reduced_by_cuts)} 제외"
    return text


def _cut_basis(leak: Leak, label: str, *, from_input: bool) -> str:
    share = round(leak.reducible_amount / leak.monthly_amount * 100) if leak.monthly_amount else 0
    if from_input:
        return (
            f"입력한 {leak.category} 월 {won(leak.monthly_amount)} 중 "
            f"{won(leak.reducible_amount)}, 약 {share}%"
        )
    count = f"(월 {times(leak.monthly_count)})" if leak.monthly_count >= 1 else ""
    return (
        f"{label} 월평균 {won(leak.monthly_amount)}{count} 중 "
        f"{won(leak.reducible_amount)}, 약 {share}%"
    )


def _met_conditions(c: ProductCandidate) -> str:
    """충족할 수 있는 우대 조건. 계좌·카드를 옮겨야 하는 조건은 '옮기면 충족'이라고 밝힌다."""
    met = [
        f"{p.text} (급여 계좌·카드를 이 은행으로 옮기면 충족, 지금 충족한 것이 아님)"
        if p.requires_switch
        else p.text
        for p in c.preferential_conditions
        if p.achievable is True
    ]
    return ", ".join(met) if met else "없음"


# ---------------------------------------------------------------------------
# 문장
# ---------------------------------------------------------------------------


def _narrate(
    inp: PlannerInput, drafts: list[_Draft], summary_values: dict[str, str]
) -> PlanNarrative | None:
    facts = {
        "사용자": {
            "별명": inp.profile.nickname,
            "직업": inp.profile.job,
            "거주지": inp.profile.region,
        },
        "목표": inp.goal.description,
        "행동 (순서 고정)": [
            {
                "order": i + 1,
                **d.facts,
                "자리표시자 (이 행동의 title·detail 에서만)": {
                    f"{{{k}}}": v for k, v in d.values.items()
                },
                "detail 필수 자리표시자": sorted(f"{{{k}}}" for k in d.required),
            }
            for i, d in enumerate(drafts)
        ],
        "summary 자리표시자": {
            f"{{{k}}}": f"{v} ({SUMMARY_MEANINGS[k]})" for k, v in summary_values.items()
        },
    }
    from_input = not inp.spending.transactions_known
    if from_input:  # 항목별 입력: 줄일 곳은 새는 돈이 아니라 목표를 위해 줄여 볼 지출
        facts["summary 자리표시자"]["{cut_total}"] = (
            f"{summary_values['cut_total']} (입력한 지출에서 줄일 곳을 줄여 아끼는 월 금액 합계)"
        )
    prompt = (
        "아래 실행 계획의 문장을 써라.\n"
        "자리표시자 옆 값은 참고용이고 문장에는 자리표시자를 써라.\n\n"
        + json.dumps(facts, ensure_ascii=False, indent=2)
        + (INPUT_NOTE if from_input else "")
    )
    if inp.revision_feedback:
        issues = "\n".join(f"- {i.rule_id}: {i.message}" for i in inp.revision_feedback)
        prompt += f"\n\n가드레일이 이전 계획에서 지적한 문제다. 고쳐서 써라.\n{issues}"

    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            narrative = generate_json(
                prompt, PlanNarrative, system=SYSTEM, timeout_ms=NARRATION_TIMEOUT_MS
            )
            _validate(narrative, drafts, summary_values, from_input=from_input)
            return narrative
        except (LLMError, NarrationError) as exc:
            logger.warning("실행 계획 문장 생성 실패 (%d/%d): %s", attempt, MAX_ATTEMPTS, exc)
            if isinstance(exc, NarrationError):
                prompt += f"\n\n이전 답변이 규칙을 어겼다: {exc}\n규칙을 지켜 다시 써라."
    return None


def _validate(
    narrative: PlanNarrative,
    drafts: list[_Draft],
    summary_values: dict[str, str],
    *,
    from_input: bool = False,
) -> None:
    by_order = {a.order: a for a in narrative.actions}
    if sorted(by_order) != list(range(1, len(drafts) + 1)):
        raise NarrationError(f"actions.order 는 1~{len(drafts)} 가 하나씩 있어야 합니다")
    for i, d in enumerate(drafts):
        text = by_order[i + 1]
        check_template(text.title, set(d.values))
        check_template(text.detail, set(d.values), required=d.required)
    # 대출보증으로 다시 계산한 결과가 있으면 요약에서도 해결책('직접 모을 돈')을 알린다
    required = SUMMARY_REQUIRED | ({"own_amount"} if "own_amount" in summary_values else set())
    check_template(narrative.summary, set(summary_values), required=required)
    texts = [narrative.summary] + [t for a in narrative.actions for t in (a.title, a.detail)]
    if from_input and any("새는 돈" in t for t in texts):
        raise NarrationError("거래 내역이 없는 직접 입력이다. '새는 돈' 대신 '지출 줄이기'로 써라")
    if any(FIRST_SALARY.search(t) for t in texts):
        raise NarrationError("사용자는 이미 일하고 있다. '첫 월급'이라고 쓰지 마라")
    if MONTHS_AS_EXTRA.search(narrative.summary):
        raise NarrationError(
            "{months_to_goal} 은 목표까지 걸리는 전체 기간이다. "
            "'더 걸린다'가 아니라 '총 … 걸린다'로 써라"
        )


def _fallback_summary(
    v: dict[str, str], achieves: bool, loan: HousingLoanOption | None = None
) -> str:
    head = f"매달 {v['target']}씩 모으면 {v['goal_months']} 뒤 {v['projected']}이 모여요."
    if loan:
        lead = render(
            "보증금 {house_goal} 중 {loan_amount}은 {loan_name}로 마련하고, "
            "직접 모을 {own_amount}을 모으는 계획이에요. ",
            v,
        )
        tail = f" 대출 없이 적금만 하면 {v['months_without_loan']}이 걸려요."
        result = head + (f" 직접 모을 {v['own_amount']}을 이룰 수 있어요." if achieves else "")
        return lead + result + tail
    if achieves:
        return head + f" 목표 {v['goal_amount']}을 이룰 수 있어요."
    return head + (
        f" 목표까지 {v['shortfall']}이 부족해서, "
        f"이대로면 목표 금액까지 총 {v['months_to_goal']}이 걸려요."
    )
