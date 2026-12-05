"""결과 화면의 질문 칩: 정해진 질문에 계획 결과의 값으로만 답한다.

자유 대화형 챗봇은 답과 숫자를 통제하기 어려워 두지 않는다. 대신
- 질문은 정해 둔 것만 (QuestionId), 해당하는 결과가 있을 때만 보여 준다
- 답은 템플릿에 결과 값을 넣어 만든다 (LLM 없음, 새 숫자를 만들지 않는다)
- 내보내기 전에 가드레일 문장 규칙(오인 표현·투자상품·개인정보)과 '계산값에 없는 금액'
  검사를 다시 하고, 걸린 질문은 통째로 뺀다
"""

from collections.abc import Callable

from agents import guardrail
from agents.narration import percent, product_label, won
from agents.schemas import (
    BenefitSearchResult,
    Eligibility,
    GuardrailInput,
    GuardrailResult,
    PlannerInput,
    PlanQuestion,
    ProductComparison,
    SavingsPlan,
    Severity,
    SpendingAnalysis,
    UserProfile,
)
from agents.spending import LEAK_LABELS

LLM_SKIPPED = "LLM_CHECK_SKIPPED"


def of(
    profile: UserProfile,
    spending: SpendingAnalysis,
    benefits: BenefitSearchResult,
    products: ProductComparison,
    plan: SavingsPlan,
    guard: GuardrailResult,
) -> list[PlanQuestion]:
    """보여 줄 질문과 답 (가드레일이 계획을 막았으면 없다)."""
    if guard.verdict == "block":
        return []
    inp = GuardrailInput(
        planner_input=PlannerInput(
            profile=profile,
            goal=plan.goal,
            spending=spending,
            benefits=benefits,
            products=products,
            housing_loan=plan.loan_option,
        ),
        plan=plan,
    )
    makers: list[Callable[[GuardrailInput, GuardrailResult], PlanQuestion | None]] = [
        _why_product,
        _why_amount,
        _leaks,
        _policy_saving,
        _benefits,
        _check,
    ]
    found = [q for make in makers if (q := make(inp, guard)) is not None]
    return [q for q in found if _passes(inp, q)]


def _passes(inp: GuardrailInput, q: PlanQuestion) -> bool:
    """가드레일 문장 규칙과 금액 검사를 계획 문장과 똑같이 한다."""
    texts = [(f"questions.{q.question_id}[{i}]", line) for i, line in enumerate(q.answer)]
    return not guardrail.answer_issues(inp, texts)


def _why_product(inp: GuardrailInput, _guard: GuardrailResult) -> PlanQuestion | None:
    products = inp.planner_input.products
    pick = next(
        (c for c in products.candidates if c.product_code == products.recommended_product_code),
        None,
    )
    if pick is None:
        return None
    name = product_label(pick.bank_name, pick.product_name)
    best = pick.expected_maturity_amount >= max(
        c.expected_maturity_amount for c in products.candidates
    )
    answer = [
        f"비교한 적금 {len(products.candidates)}개 중 매달 {won(pick.monthly_deposit)}씩 "
        f"{pick.save_term_months}개월 넣었을 때 받는 돈이 {won(pick.expected_maturity_amount)}"
        + (f"으로 가장 많은 {name}을 골랐어요." if best else f"인 {name}을 골랐어요."),
        f"내가 받을 금리는 {percent(pick.expected_rate)}예요 (최고 {percent(pick.max_rate)}). "
        "우대 금리는 채울 수 있다고 판단한 조건만 넣고, 모르는 조건은 '확인 필요'로 뺐어요.",
    ]
    # '매월저축 우대금리 : 만기 전월까지 …' 처럼 긴 원문은 이름만
    met = [p.text.split(" : ")[0].strip() for p in pick.preferential_conditions if p.achievable]
    if met:
        answer.append("넣은 우대 조건: " + ", ".join(met[:3]) + ".")
    if any(p.requires_switch and p.achievable for p in pick.preferential_conditions):
        answer.append("급여 계좌·카드를 이 은행으로 옮겨야 채우는 조건이 들어 있어요.")
    if pick.disclosure_month:
        y, m = pick.disclosure_month[:4], int(pick.disclosure_month[4:])
        answer.append(f"금리는 금감원 공시 {y}년 {m}월 기준이에요.")
    return PlanQuestion(
        question_id="why_product",
        question="왜 이 적금이에요?",
        answer=answer,
        basis="적금 비교 · 후보별 예상 금리와 만기 수령액",
    )


def _why_amount(inp: GuardrailInput, _guard: GuardrailResult) -> PlanQuestion | None:
    basis = inp.planner_input.products.deposit_basis
    if basis is None:
        return None
    goal = inp.plan.goal
    cut = "새는 돈" if inp.planner_input.spending.transactions_known else "지출"
    if basis.savings_capacity < 0:
        first = f"지금은 쓰는 돈이 버는 돈보다 매달 {won(-basis.savings_capacity)} 많아요."
    else:
        first = f"{basis.capacity_label}은 매달 {won(basis.savings_capacity)}이에요."
    answer = [first]
    if basis.reducible:
        answer.append(
            f"{cut}을 줄이면 {won(basis.reducible)}을 더 아껴 "
            f"매달 {won(basis.possible)}까지 모을 수 있어요."
        )
    answer.append(
        f"목표 {won(goal.target_amount)}을 {goal.months}개월 안에 모으려면 "
        f"매달 {won(basis.needed)}이 필요해요."
    )
    if basis.limited_by == "goal":
        answer.append(f"그래서 필요한 만큼인 {won(basis.deposit)}으로 정했어요 (만 원 단위).")
    else:
        answer.append(f"그래서 모을 수 있는 만큼인 {won(basis.deposit)}으로 정했어요 (만 원 단위).")
    return PlanQuestion(
        question_id="why_amount",
        question="매달 넣을 돈은 어떻게 정했어요?",
        answer=answer,
        basis="적금 비교 · 월 납입액 근거",
    )


def _leaks(inp: GuardrailInput, _guard: GuardrailResult) -> PlanQuestion | None:
    s = inp.planner_input.spending
    if s.transactions_known:
        top = s.top_leaks
        answer = [
            f"{s.period_start:%Y.%m.%d}~{s.period_end:%Y.%m.%d} 거래를 규칙으로 살펴봤어요: "
            "밤늦게~새벽 배달·쇼핑, 1만 원 이하 잦은 결제, 겹치는 구독, 충동구매.",
        ]
        answer += [
            f"{leak.title or LEAK_LABELS[leak.leak_type]}: 월 {won(leak.monthly_amount)} 중 "
            f"{won(leak.reducible_amount)}을 줄여 볼 수 있어요."
            for leak in top
        ]
        if not top:
            answer.append("이 기간에는 눈에 띄게 새는 돈을 찾지 못했어요.")
        answer.append("금액은 코드가 계산하고, AI는 설명 문장만 썼어요.")
    elif s.capacity_assumption:
        answer = [
            "지출 정보가 없어 새는 돈은 찾지 않았어요.",
            "거래 내역 파일을 올리면 밤늦은 배달·잦은 소액 결제·겹치는 구독을 찾아 드려요.",
        ]
    else:
        answer = [
            "항목별 지출만 넣어 거래 하나하나는 모르기 때문에 새는 돈은 찾지 않았어요.",
            "대신 목표까지 모자란 만큼, 줄이기 쉬운 항목에서 줄여 볼 금액을 제안했어요.",
        ]
    return PlanQuestion(
        question_id="leaks",
        question="새는 돈은 어떻게 찾았어요?",
        answer=answer,
        basis="지출 분석 · 새는 돈 판정 규칙",
    )


def _policy_saving(inp: GuardrailInput, _guard: GuardrailResult) -> PlanQuestion | None:
    o = inp.planner_input.products.policy_option
    if o is None:
        return None
    compare = product_label(o.compare_bank_name, o.compare_product_name)
    answer = [
        f"매달 {won(o.monthly_deposit)}씩 {o.term_months}개월 넣는다고 같은 조건으로 비교했어요.",
        f"{o.name}은 {won(o.maturity_amount)}, {compare}은 {won(o.compare_maturity_amount)}을 "
        "받을 것으로 예상돼요.",
    ]
    if o.extra_amount > 0:
        answer.append(
            f"{o.name}이 {won(o.extra_amount)} 더 많아요. 정부 기여금 "
            f"{won(o.government_contribution)}과 비과세 이자 덕분이에요."
        )
    elif o.extra_amount < 0:
        answer.append(f"이 조건에서는 {compare}이 {won(-o.extra_amount)} 더 많아요.")
    if not o.open_now and o.application_note:
        answer.append(o.application_note)
    return PlanQuestion(
        question_id="policy_saving",
        question=f"{o.name}이랑 뭐가 달라요?",
        answer=answer,
        basis="적금 비교 · 정책 적금 같은 조건 비교",
    )


def _benefits(inp: GuardrailInput, _guard: GuardrailResult) -> PlanQuestion | None:
    items = inp.planner_input.benefits.benefits
    if not items:
        return None
    eligible = [b for b in items if b.eligibility == Eligibility.ELIGIBLE]
    check = [b for b in items if b.eligibility == Eligibility.NEEDS_CHECK]
    answer = [
        f"온통청년 정책 {len(items)}개를 나이·사는 곳·소득·주거 같은 공고 조건으로 판정했어요.",
    ]
    if eligible:
        answer.append("받을 수 있어요: " + ", ".join(b.name for b in eligible[:3]) + ".")
    if check:
        answer.append(
            f"확인이 필요한 정책 {len(check)}개는 아직 모르는 조건을 카드에 따로 적어 뒀어요."
        )
    answer.append("최종 자격은 신청할 때 기관이 심사해요.")
    return PlanQuestion(
        question_id="benefits",
        question="혜택 자격은 어떻게 판정했어요?",
        answer=answer,
        basis="혜택 탐색 · 정책별 자격 판정",
    )


def _check(_inp: GuardrailInput, guard: GuardrailResult) -> PlanQuestion | None:
    if not guard.checks:
        return None
    passed = sum(1 for c in guard.checks if c.status == "pass")
    answer = [
        f"가드레일이 규칙 {len(guard.checks)}개로 점검했고 {passed}개를 바로 통과했어요: "
        "오인 표현, 투자상품 언급, 개인정보, 금액이 계산값과 맞는지, 근거와 자격.",
    ]
    if guard.amounts:
        answer.append(f"문장 속 금액 {len(guard.amounts)}개를 계산값과 하나씩 맞춰 봤어요.")
    if guard.fixed:
        answer.append(f"걸린 문장 {len(guard.fixed)}개는 고쳐 쓴 뒤 내보냈어요.")
    if any(i.rule_id == LLM_SKIPPED and i.severity == Severity.WARNING for i in guard.issues):
        answer.append("이번에는 AI 문장 검사가 시간 안에 끝나지 않아 규칙 검사만 했어요.")
    answer.append("이 질문의 답도 같은 규칙을 통과한 것만 보여 드려요.")
    return PlanQuestion(
        question_id="check",
        question="이 계획은 어떻게 검증했어요?",
        answer=answer,
        basis="가드레일 · 점검 기록",
    )
