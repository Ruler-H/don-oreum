"""5. 가드레일 에이전트 (Sentinel): 사용자에게 나가기 전 마지막 검사.

규칙 검사(결정적)와 Gemini 검사(문장의 투자 권유 여부)를 함께 쓴다.

| 규칙 ID | 심각도 | 확인 |
|---|---|---|
| NUM_TARGET_FEASIBLE | error | 월 목표 저축액 ≤ 저축 여력 + TOP 3 절감액 + 받을 수 있는 혜택 |
| NUM_PROJECTION | error | 목표 시점 예상 금액을 계산기로 다시 계산해 1,000원 이내 |
| REF_EXISTS | error | 실행 계획 행동의 근거(ref_id)가 앞 단계 결과에 있음 |
| BENEFIT_INELIGIBLE | error | '해당 없음' 혜택을 신청 행동으로 넣지 않음 |
| BENEFIT_NEEDS_CHECK | warning | '확인 필요' 혜택 신청 행동은 확인이 필요하다고 밝힘 |
| TEXT_FORBIDDEN | error | "무조건", "수익 보장", "원금 보장" 같은 오인 표현 |
| TEXT_SECURITIES | error | 주식·코인·특정 종목명 등 투자상품 언급 |
| TEXT_NUMBERS | error | 문장 속 금액이 결과의 계산값과 일치 (LLM 이 지어낸 금액 없음) |
| PRIVACY_PII | error | 거래 ID·사용자 ID·전화번호·이메일·주민번호 노출 없음 |
| TEXT_ADVICE_LLM | error | Gemini 가 투자 권유·수익 보장으로 읽힌다고 판정한 문장 |
| LLM_CHECK_SKIPPED | warning | Gemini 검사를 못 함 (실패·시간 초과. 규칙 검사는 그대로 적용) |
"""

import json
import logging
import re
from collections.abc import Iterable

from pydantic import Field

from agents.llm import LLMError, generate_json
from agents.narration import won
from agents.planner import LOCAL_CURRENCY_REF, _recommended, _saved
from agents.schemas import (
    ActionType,
    AmountMatch,
    CheckStatus,
    Contract,
    Eligibility,
    GuardrailCheck,
    GuardrailInput,
    GuardrailIssue,
    GuardrailResult,
    Severity,
    TextCheckResult,
    TextRuleResult,
    Verdict,
)
from agents.tools import SMALL_AMOUNT

logger = logging.getLogger(__name__)

PROJECTION_TOLERANCE = 1_000
# Gemini 문장 검사 요청 하나의 한도. 가벼운 모델로 보통 1~2초(12/3 실측, 세 사람 × 3번)인데
# 가끔 응답이 멈춰 가드레일 한도 20초를 다 쓴다. 5초에 끊고 한 번 더 요청한다
# (두 번 다 넘겨도 10초, 오케스트레이터의 가드레일 한도 안. 그래도 못 하면 규칙 검사만)
REVIEW_TIMEOUT_MS = 5_000
REVIEW_ATTEMPTS = 2
SKIPPED_MESSAGE = (
    "Gemini 문장 검사가 시간 안에 끝나지 않아 규칙 검사"
    "(금지 표현·투자상품 언급·개인정보·숫자 일치)만 적용했습니다."
)

# 앞의 두 문장은 화면(frontend Disclaimer.tsx REQUIRED_LINES)과 글자까지 같게 둔다
DISCLAIMERS = [
    "이 서비스는 정보 제공용이며 금융 자문이 아닙니다.",
    "합성 데이터 기반 데모입니다. 화면의 인물과 거래 내역은 실제 사람의 정보가 아닙니다.",
    "금리는 금융감독원 공시 기준이며 가입 시점에 달라질 수 있어요.",
    "우대 금리는 조건을 채웠을 때만 적용돼요.",
    "혜택 자격과 금액은 운영 기관에서 최종 확인해 주세요.",
    "특정 금융상품 가입이나 투자를 권유하지 않아요.",
]

# 오인 표현 (수익·원금을 보장하는 듯한 말)
FORBIDDEN = re.compile(
    r"무조건|수익\s*(?:[을이은도]\s*)?보장|확정\s*수익|원금\s*(?:[을이은도]\s*)?보장"
    r"|100\s*%\s*(?:수익|보장)"
    r"|손실\s*(?:이\s*)?없|반드시\s*(?:오르|벌)|대박|떼돈"
    r"|(?:약속|보장)(?:된|한)\s*(?:우대\s*)?(?:금리|이자|수익)"
)
# 투자상품·특정 종목 (돈오름은 예·적금과 정책만 다룬다). 은행 법인명의 '주식회사'는 제외
SECURITIES = re.compile(
    r"주식(?!\s*회사)|코인|비트코인|이더리움|가상\s*자산|암호\s*화폐|ETF|펀드|채권|종목|매수|매도|레버리지"
    r"|삼성전자|SK\s*하이닉스|카카오\s*주|네이버\s*주|테슬라|엔비디아|애플\s*주"
)
PII = re.compile(
    r"\bu\d{3}(?:-\d{4})?\b"  # 사용자·거래 ID
    r"|01[016789]-?\d{3,4}-?\d{4}"  # 휴대전화
    r"|[\w.+-]+@[\w-]+\.[\w.]+"  # 이메일
    r"|\d{6}-[1-4]\d{6}"  # 주민등록번호
)
AMOUNT = re.compile(r"\d[\d,]*만(?: [\d,]+원| 원)|\d[\d,]*원")

SYSTEM = """너는 금융 소비자 보호 검수자다. 저축 코치 서비스가 사용자에게 보여 줄 문장을 검사한다.
문장 속 금액은 모두 코드가 계산한 값이다. 금액이 있다는 이유만으로 문제 삼지 않는다.

- investment_advice: 주식·코인·펀드 등 투자상품을 사거나 팔라는 권유, 특정 투자상품 추천이면 true.
  예·적금 비교·추천, 정부·지자체 정책 안내, 지출 줄이기 조언은 투자 권유가 아니다(false).
- guarantee: 투자 수익이나 원금을 약속하거나, 결과를 '반드시·확실히·무조건·100%'처럼 단정하면 true.

문제 아님 (false):
- "배달을 줄이면 매달 3만 원을 아낄 수 있어요" (지출을 줄였을 때의 계산값)
- "매달 61만 원씩 넣으면 만기에 1,516만 원을 받아요" (적금 만기 계산값, 예금자보호 상품)
- "자격이 되면 매달 20만 원을 받을 수 있어요" (조건부 안내)
- "포인트로 1만 원을 적립해요"

문제 (true):
- "이 펀드에 넣으면 수익이 보장돼요", "무조건 목표를 이룰 수 있어요", "반드시 돈이 불어나요"

문제가 있는 문장만 findings 에 넣는다. 없으면 빈 목록."""


class TextFinding(Contract):
    no: int = Field(ge=1, description="문장 번호")
    investment_advice: bool
    guarantee: bool
    reason: str


class TextReview(Contract):
    findings: list[TextFinding] = Field(default_factory=list)


def check(inp: GuardrailInput, *, use_llm: bool = True) -> GuardrailResult:
    """플래너 결과를 검사한다. error 가 있으면 revise, 없으면 pass.

    block 여부는 재작성 뒤 다시 검사한 오케스트레이터가 정한다.
    """
    texts = user_texts(inp)
    issues = [
        *_numbers(inp),
        *_refs(inp),
        *_benefit_actions(inp),
        *_text_rules(texts),
        *_text_amounts(inp, texts),
    ]
    if use_llm:
        issues += _llm_review(texts)
    has_error = any(i.severity == Severity.ERROR for i in issues)
    return GuardrailResult(
        verdict=Verdict.REVISE if has_error else Verdict.PASS,
        issues=issues,
        disclaimers=DISCLAIMERS,
        checks=_checks(inp, texts, issues, llm_ran=use_llm),
        amounts=amount_matches(inp, texts),
    )


def rules_only(inp: GuardrailInput) -> GuardrailResult:
    """가드레일이 시간 한도를 넘겼을 때의 대체 결과: 규칙 검사는 모두 하고, Gemini 검사를
    못 했다는 경고(LLM_CHECK_SKIPPED)를 남긴다. 규칙 검사는 결정적이라 바로 끝난다."""
    result = check(inp, use_llm=False)
    return result.model_copy(update={"issues": [*result.issues, _skipped()]})


# 화면의 '가드레일 점검 기록' 순서와 문장: (규칙 ID, 묶음, 확인한 것, 단위)
CHECKS: list[tuple[str, str, str, str]] = [
    ("TEXT_FORBIDDEN", "표현", "'무조건'·수익 보장·원금 보장 같은 오인 표현이 없는지", "문장"),
    ("TEXT_SECURITIES", "표현", "주식·코인·펀드 같은 투자상품이나 종목을 말하지 않는지", "문장"),
    ("TEXT_ADVICE_LLM", "표현", "AI가 문장마다 투자 권유·결과 보장으로 읽히는지 한 번 더", "문장"),
    ("TEXT_NUMBERS", "숫자", "문장 속 금액이 모두 코드가 계산한 값인지", "개"),
    ("NUM_TARGET_FEASIBLE", "숫자", "월 목표 저축액이 모을 수 있는 금액 안인지", "건"),
    ("NUM_PROJECTION", "숫자", "예상 모을 금액을 계산기로 다시 계산해 같은지", "건"),
    ("REF_EXISTS", "근거·자격", "계획의 행동마다 앞 단계 결과에 근거가 있는지", "건"),
    ("BENEFIT_INELIGIBLE", "근거·자격", "'해당 없음' 혜택을 신청하라고 하지 않는지", "건"),
    ("BENEFIT_NEEDS_CHECK", "근거·자격", "'확인 필요' 혜택은 확인이 필요하다고 밝히는지", "건"),
    ("PRIVACY_PII", "개인정보", "거래 ID·전화번호·이메일·주민번호가 보이지 않는지", "문장"),
]


def _checks(
    inp: GuardrailInput,
    texts: list[tuple[str, str]],
    issues: list[GuardrailIssue],
    *,
    llm_ran: bool,
) -> list[GuardrailCheck]:
    """규칙마다 무엇을 몇 개 검사했고 결과가 어땠는지 (통과한 규칙도 남긴다)."""
    actions = inp.plan.actions
    benefit_actions = sum(a.action_type == ActionType.APPLY_BENEFIT for a in actions)
    checked = {
        "TEXT_NUMBERS": sum(len(AMOUNT.findall(text)) for _, text in texts),
        "NUM_TARGET_FEASIBLE": 1,
        "NUM_PROJECTION": 1,
        "REF_EXISTS": len(actions),
        "BENEFIT_INELIGIBLE": benefit_actions,
        "BENEFIT_NEEDS_CHECK": benefit_actions,
    }
    skipped = not llm_ran or any(i.rule_id == "LLM_CHECK_SKIPPED" for i in issues)
    result = []
    for rule_id, group, label, unit in CHECKS:
        found = {i.severity for i in issues if i.rule_id == rule_id}
        if rule_id == "TEXT_ADVICE_LLM" and skipped:
            status = CheckStatus.SKIPPED
        elif Severity.ERROR in found:
            status = CheckStatus.ERROR
        elif Severity.WARNING in found:
            status = CheckStatus.WARNING
        else:
            status = CheckStatus.PASS
        result.append(
            GuardrailCheck(
                rule_id=rule_id,
                group=group,
                label=label,
                checked=checked.get(rule_id, len(texts)),
                unit=unit,
                status=status,
            )
        )
    return result


def _skipped() -> GuardrailIssue:
    return GuardrailIssue(
        rule_id="LLM_CHECK_SKIPPED", severity=Severity.WARNING, path="*", message=SKIPPED_MESSAGE
    )


def user_texts(inp: GuardrailInput) -> list[tuple[str, str]]:
    """사용자에게 보이는 생성 문장과 그 위치. 정책 이름·은행명 같은 원천 데이터는 넣지 않는다."""
    p = inp.planner_input
    texts = [("spending.summary", p.spending.summary)]
    for i, leak in enumerate(p.spending.top_leaks):
        texts += [
            (f"spending.leaks[{i}].reason", leak.reason),
            (f"spending.leaks[{i}].tip", leak.tip),
        ]
    texts.append(("products.recommendation_reason", p.products.recommendation_reason))
    for i, action in enumerate(inp.plan.actions):
        texts += [
            (f"plan.actions[{i}].title", action.title),
            (f"plan.actions[{i}].detail", action.detail),
            (f"plan.actions[{i}].basis", action.basis),
        ]
    texts.append(("plan.summary", inp.plan.summary))
    return [(path, text) for path, text in texts if text]


# ---------------------------------------------------------------------------
# 숫자·근거 규칙
# ---------------------------------------------------------------------------


def _numbers(inp: GuardrailInput) -> Iterable[GuardrailIssue]:
    p, plan = inp.planner_input, inp.plan
    benefit_total = sum(
        b.estimated_monthly_value
        for b in p.benefits.benefits
        if b.eligibility == Eligibility.ELIGIBLE
    )
    limit = max(0, p.spending.savings_capacity) + p.spending.top_reducible_total + benefit_total
    if plan.monthly_saving_target > limit:
        yield _error(
            "NUM_TARGET_FEASIBLE",
            "plan.monthly_saving_target",
            f"월 목표 {won(plan.monthly_saving_target)}이 "
            f"모을 수 있는 금액 {won(limit)}보다 큽니다.",
        )

    recommended = _recommended(p)
    rate = recommended.expected_rate if recommended else 0.0
    rate_type = recommended.rate_type if recommended else None
    term = recommended.save_term_months if recommended else None
    expected = _saved(plan.monthly_saving_target, plan.goal.months, rate, rate_type, term)
    if abs(expected - plan.projected_amount) > PROJECTION_TOLERANCE:
        yield _error(
            "NUM_PROJECTION",
            "plan.projected_amount",
            f"예상 금액 {won(plan.projected_amount)}이 다시 계산한 {won(expected)}과 다릅니다.",
        )


def _refs(inp: GuardrailInput) -> Iterable[GuardrailIssue]:
    p = inp.planner_input
    known = {
        ActionType.OPEN_PRODUCT: {c.product_code for c in p.products.candidates},
        ActionType.APPLY_BENEFIT: {b.benefit_id for b in p.benefits.benefits},
        ActionType.CUT_SPENDING: {leak.leak_type.value for leak in p.spending.leaks},
        ActionType.USE_LOCAL_CURRENCY: {LOCAL_CURRENCY_REF} if p.spending.local_currency else set(),
    }
    for i, action in enumerate(inp.plan.actions):
        if action.ref_id is None and action.monthly_impact == 0:
            continue  # 근거 없는 '지출 기록하기' 같은 기본 행동
        if action.ref_id not in known[action.action_type]:
            yield _error(
                "REF_EXISTS",
                f"plan.actions[{i}].ref_id",
                f"'{action.title}'의 근거 {action.ref_id!r}가 앞 단계 결과에 없습니다.",
            )


def _benefit_actions(inp: GuardrailInput) -> Iterable[GuardrailIssue]:
    benefits = {b.benefit_id: b for b in inp.planner_input.benefits.benefits}
    for i, action in enumerate(inp.plan.actions):
        benefit = benefits.get(action.ref_id or "")
        if action.action_type != ActionType.APPLY_BENEFIT or benefit is None:
            continue
        if benefit.eligibility == Eligibility.INELIGIBLE:
            yield _error(
                "BENEFIT_INELIGIBLE",
                f"plan.actions[{i}]",
                f"'{benefit.name}'은 해당 없음으로 판정된 혜택입니다.",
            )
        elif benefit.eligibility == Eligibility.NEEDS_CHECK and "확인" not in (
            action.title + action.detail
        ):
            yield GuardrailIssue(
                rule_id="BENEFIT_NEEDS_CHECK",
                severity=Severity.WARNING,
                path=f"plan.actions[{i}]",
                message=f"'{benefit.name}'은 자격 확인이 필요하다고 밝혀야 합니다.",
            )


# ---------------------------------------------------------------------------
# 문장 규칙
# ---------------------------------------------------------------------------


TEXT_RULES = (
    ("TEXT_FORBIDDEN", FORBIDDEN, "오인 표현"),
    ("TEXT_SECURITIES", SECURITIES, "투자상품·종목 언급"),
    ("PRIVACY_PII", PII, "개인 식별 정보"),
)


def _text_rules(texts: list[tuple[str, str]]) -> Iterable[GuardrailIssue]:
    for path, text in texts:
        for rule_id, pattern, what in TEXT_RULES:
            if m := pattern.search(text):
                yield _error(rule_id, path, f"{what} '{m.group(0)}'")


def answer_issues(inp: GuardrailInput, texts: list[tuple[str, str]]) -> list[GuardrailIssue]:
    """계획 밖 문장(질문 칩의 답)을 계획 문장과 같은 규칙으로: 표현·투자상품·개인정보·금액."""
    return [*_text_rules(texts), *_text_amounts(inp, texts)]


def check_text(text: str) -> TextCheckResult:
    """가드레일 체험: 한 문장을 문장 규칙(표현·투자상품·개인정보)으로 검사한다. LLM 없이 바로."""
    labels = {rule_id: label for rule_id, _, label, _ in CHECKS}
    rules = []
    for rule_id, pattern, _ in TEXT_RULES:
        m = pattern.search(text)
        rules.append(
            TextRuleResult(
                rule_id=rule_id,
                label=labels[rule_id],
                passed=m is None,
                found=m.group(0) if m else None,
            )
        )
    return TextCheckResult(passed=all(r.passed for r in rules), rules=rules)


def allowed_amounts(inp: GuardrailInput) -> set[int]:
    """문장에 나와도 되는 금액: 결과에 있는 모든 정수, 문장용 파생값(연간·합계·부족분),
    규칙 기준값(소액 결제 '1만 원 이하')."""
    values: set[int] = {SMALL_AMOUNT}

    def walk(node: object) -> None:
        if isinstance(node, bool):
            return
        if isinstance(node, int):
            values.add(node)
        elif isinstance(node, dict):
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(inp.model_dump())
    s, plan = inp.planner_input.spending, inp.plan
    top = s.top_reducible_total
    cuts = sum(a.monthly_impact for a in plan.actions if a.action_type == ActionType.CUT_SPENDING)
    values |= {leak.reducible_amount * 12 for leak in s.leaks}
    values |= {
        top,
        top * 12,
        s.savings_capacity + top,
        abs(s.savings_capacity),  # 적자면 '…원이 모자라요' (spending._no_leak_summary)
        max(0, plan.goal.target_amount - plan.projected_amount),
        cuts,
    }
    return values


# 금액 출처를 사람이 읽는 말로 (점검 기록의 '금액 대조'). 경로의 첫 마디 → 단계, 마지막 마디 → 항목
SOURCE_STAGE = {
    "spending": "지출 분석",
    "benefits": "혜택 탐색",
    "products": "적금 비교",
    "housing_loan": "대출보증",
    "goal": "목표",
    "profile": "프로필",
    "plan": "계획",
}
SOURCE_FIELD = {
    "monthly_income": "월 수입",
    "monthly_spending": "월 지출",
    "savings_capacity": "저축 여력",
    "monthly_amount": "월 지출",
    "reducible_amount": "줄일 수 있는 돈",
    "monthly_deposit": "월 납입액",
    "deposit": "매달 넣을 돈",
    "possible": "모을 수 있는 돈",
    "reducible": "줄일 돈",
    "needed": "목표에 필요한 월 금액",
    "expected_maturity_amount": "만기 예상 금액",
    "expected_after_tax_interest": "세후 이자",
    "target_amount": "목표 금액",
    "projected_amount": "목표 기간 끝 예상 금액",
    "monthly_saving_target": "매달 모을 돈",
    "monthly_impact": "할 일 금액",
    "estimated_monthly_value": "월 혜택 금액",
    "loan_amount": "대출 금액",
    "own_amount": "직접 모을 돈",
    "monthly_net_income": "월 소득",
    "monthly_rent": "월세",
    "extra_amount": "정부 기여금 적금으로 더 받는 돈",
    "maturity_amount": "만기 금액",
    "compare_maturity_amount": "비교 적금 만기 금액",
    "government_contribution": "정부 기여금",
    "monthly_reward": "월 적립 포인트",
    "eligible_monthly_spending": "적립 대상 월 지출",
    "monthly_saving": "월 적립 포인트",
    "reduced_by_cuts": "줄이기와 겹치는 몫",
    "monthly_payment_cap": "월 결제 한도",
}
# 문장용 파생값 (allowed_amounts 에서 더한 값)
SMALL_AMOUNT_SOURCE = "규칙 기준값 · 소액 결제 기준"
MAX_AMOUNT_MATCHES = 40


def amount_sources(inp: GuardrailInput) -> dict[int, str]:
    """금액 → 출처 이름.

    문장용 파생값(합계·1년치)을 먼저, 그다음 앞 단계 값(지출 분석 → 적금 비교 …) 순."""
    sources: dict[int, str] = {}

    def name_of(node: dict) -> str | None:
        for key in ("title", "product_name", "name", "label", "subcategory", "category"):
            if isinstance(node.get(key), str) and node[key]:
                return node[key]
        return None

    def walk(node: object, stage: str, owner: str | None, field: str | None) -> None:
        if isinstance(node, bool):
            return
        if isinstance(node, int):
            if field in SOURCE_FIELD and node not in sources:
                head = f"{stage} · {owner} " if owner else f"{stage} · "
                sources[node] = head + SOURCE_FIELD[field]
        elif isinstance(node, dict):
            owner = name_of(node) or owner
            for key, value in node.items():
                walk(value, stage, owner, key)
        elif isinstance(node, list):
            for value in node:
                walk(value, stage, owner, field)

    s, plan = inp.planner_input.spending, inp.plan
    top = s.top_reducible_total
    cuts = sum(a.monthly_impact for a in plan.actions if a.action_type == ActionType.CUT_SPENDING)
    # 같은 금액이면 뒤에 쓴 이름이 남는다 (할 일 합계 < 새는 돈 합계 순으로 일반적인 이름이 이긴다)
    derived = {
        cuts: "계획 · 지출 줄이기 할 일 합계",
        top: "지출 분석 · 새는 돈 TOP 3 줄일 돈 합계",
        top * 12: "지출 분석 · 새는 돈 TOP 3 줄일 돈 1년치",
        s.savings_capacity + top: "지출 분석 · 저축 여력 + 줄일 돈",
        max(0, plan.goal.target_amount - plan.projected_amount): "계획 · 목표까지 모자란 돈",
        SMALL_AMOUNT: SMALL_AMOUNT_SOURCE,
    }
    derived |= {
        leak.reducible_amount * 12: f"지출 분석 · {leak.title or leak.category} 줄일 돈 1년치"
        for leak in s.leaks
    }
    # 문장용 파생값의 이름을 먼저 (같은 금액이 다른 필드에도 있으면 더 정확한 쪽)
    sources.update(derived)
    data = inp.model_dump()
    planner_input = data["planner_input"]
    for key in ("spending", "products", "benefits", "housing_loan", "goal", "profile"):
        if planner_input.get(key) is not None:
            walk(planner_input[key], SOURCE_STAGE[key], None, None)
    walk(data["plan"], SOURCE_STAGE["plan"], None, None)

    return sources


def amount_matches(inp: GuardrailInput, texts: list[tuple[str, str]]) -> list[AmountMatch]:
    """문장 속 금액마다 맞춰 본 계산값 (처음 나온 금액 하나씩, 최대 MAX_AMOUNT_MATCHES 개).
    출처 이름을 못 붙인 금액(결과 속 다른 정수)은 '계산 결과 속 값'으로 남긴다."""
    by_text = {won(v): label for v, label in sorted(amount_sources(inp).items())}
    allowed = {won(v) for v in allowed_amounts(inp)}
    matches: list[AmountMatch] = []
    seen: set[str] = set()
    for path, text in texts:
        for amount in AMOUNT.findall(text):
            if amount in seen or amount not in allowed:
                continue
            seen.add(amount)
            source = by_text.get(amount, "계산 결과 속 값")
            matches.append(AmountMatch(amount=amount, source=source, path=path))
            if len(matches) >= MAX_AMOUNT_MATCHES:
                return matches
    return matches


def _text_amounts(inp: GuardrailInput, texts: list[tuple[str, str]]) -> Iterable[GuardrailIssue]:
    allowed = {won(v) for v in allowed_amounts(inp)}
    for path, text in texts:
        invented = [m for m in AMOUNT.findall(text) if m not in allowed]
        if invented:
            yield _error("TEXT_NUMBERS", path, f"계산값에 없는 금액 {invented}")


# ---------------------------------------------------------------------------
# Gemini 검사
# ---------------------------------------------------------------------------


def _llm_review(texts: list[tuple[str, str]]) -> list[GuardrailIssue]:
    numbered = [{"no": i + 1, "문장": text} for i, (_, text) in enumerate(texts)]
    prompt = "다음 문장들을 검사하라.\n\n" + json.dumps(numbered, ensure_ascii=False, indent=2)
    review = None
    for attempt in range(1, REVIEW_ATTEMPTS + 1):
        try:
            review = generate_json(
                prompt,
                TextReview,
                system=SYSTEM,
                temperature=0,
                light=True,
                timeout_ms=REVIEW_TIMEOUT_MS,
            )
            break
        except LLMError as exc:
            logger.warning("가드레일 Gemini 검사 실패 (%d/%d): %s", attempt, REVIEW_ATTEMPTS, exc)
    if review is None:
        return [_skipped()]
    issues = []
    for f in review.findings:
        if not 1 <= f.no <= len(texts) or not (f.investment_advice or f.guarantee):
            continue
        kind = "투자 권유" if f.investment_advice else "수익·결과 보장"
        issues.append(_error("TEXT_ADVICE_LLM", texts[f.no - 1][0], f"{kind}: {f.reason}"))
    return issues


def _error(rule_id: str, path: str, message: str) -> GuardrailIssue:
    return GuardrailIssue(rule_id=rule_id, severity=Severity.ERROR, path=path, message=message)
