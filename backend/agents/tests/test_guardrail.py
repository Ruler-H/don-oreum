"""가드레일 규칙 검사 테스트. Gemini 검사는 mock 한다."""

from unittest.mock import patch

import pytest

from agents import guardrail
from agents.guardrail import TextFinding, TextReview
from agents.llm import LLMError
from agents.schemas import (
    ActionType,
    Benefit,
    BenefitType,
    Eligibility,
    GuardrailInput,
    PlanAction,
    Verdict,
)
from agents.tests.test_planner import planner_input


def plan_and_input(benefits=()):
    from agents import planner

    inp = planner_input(benefits=benefits)
    with patch.object(planner, "generate_json", side_effect=LLMError("x")):
        plan = planner.make_plan(inp)
    return inp, plan


NO_FINDINGS = TextReview()


def check(inp, plan, review=NO_FINDINGS, **plan_updates):
    if plan_updates:
        plan = plan.model_copy(update=plan_updates)
    with patch.object(guardrail, "generate_json", return_value=review) as llm:
        result = guardrail.check(GuardrailInput(planner_input=inp, plan=plan))
    return result, llm


def rule_ids(result):
    return {i.rule_id for i in result.issues}


def test_계산기와_템플릿으로_만든_계획은_통과한다():
    inp, plan = plan_and_input()

    result, llm = check(inp, plan)

    assert result.verdict == Verdict.PASS
    assert result.issues == []
    assert result.disclaimers == guardrail.DISCLAIMERS
    assert llm.call_args.kwargs["temperature"] == 0


@pytest.mark.parametrize(
    ("text", "rule"),
    [
        ("무조건 모을 수 있어요", "TEXT_FORBIDDEN"),
        ("수익 보장 상품이에요", "TEXT_FORBIDDEN"),
        ("원금을 보장해요", "TEXT_FORBIDDEN"),
        # 조사 '이·은·도'가 붙어도 잡는다 (12/5 이전에는 통과했다)
        ("이 상품은 수익이 보장돼요", "TEXT_FORBIDDEN"),
        ("원금은 보장되니 안심하세요", "TEXT_FORBIDDEN"),
        ("약속된 우대 금리를 모두 챙겨요", "TEXT_FORBIDDEN"),
        ("남는 돈으로 삼성전자를 사 보세요", "TEXT_SECURITIES"),
        ("비트코인 대신 적금", "TEXT_SECURITIES"),
        ("ETF 에 넣어 보세요", "TEXT_SECURITIES"),
        ("u001-0012 거래를 보면", "PRIVACY_PII"),
        ("010-1234-5678 로 연락", "PRIVACY_PII"),
        ("매달 37만 원을 아껴요", "TEXT_NUMBERS"),  # 결과에 없는 금액
    ],
)
def test_문장_규칙(text, rule):
    inp, plan = plan_and_input()

    result, _ = check(inp, plan, summary=text)

    assert rule in rule_ids(result)
    assert result.verdict == Verdict.REVISE
    assert any(i.path == "plan.summary" for i in result.issues)


def test_은행_법인명_주식회사는_투자상품이_아니다():
    inp, plan = plan_and_input()

    result, _ = check(inp, plan, summary="주식회사 카카오뱅크 적금에 매달 59만 원씩 넣어요.")

    assert "TEXT_SECURITIES" not in rule_ids(result)


def test_계산값에_있는_금액은_통과한다():
    inp, plan = plan_and_input()
    text = "매달 59만 원씩 모으면 724만 2,230원이 모여요."

    result, _ = check(inp, plan, summary=text)

    assert "TEXT_NUMBERS" not in rule_ids(result)


def test_새는_돈_규칙_기준값은_지어낸_금액이_아니다():
    # Gemini 실패 때 나가는 규칙 문장: "편의점 1만 원 이하 결제가 월 평균 12회, …"
    inp, plan = plan_and_input()

    result, _ = check(inp, plan, summary="편의점 1만 원 이하 결제가 자주 있어요.")

    assert "TEXT_NUMBERS" not in rule_ids(result)


def test_Gemini_가_투자_권유로_본_문장은_오류():
    inp, plan = plan_and_input()
    texts = guardrail.user_texts(GuardrailInput(planner_input=inp, plan=plan))
    review = TextReview(
        findings=[
            TextFinding(no=len(texts), investment_advice=True, guarantee=False, reason="권유"),
            TextFinding(no=1, investment_advice=False, guarantee=False, reason="문제 없음"),
        ]
    )

    result, llm = check(inp, plan, review)

    [issue] = result.issues
    assert (issue.rule_id, issue.path) == ("TEXT_ADVICE_LLM", texts[-1][0])
    assert "투자 권유" in issue.message
    assert texts[0][1] in llm.call_args.args[0]


def test_Gemini_검사를_못_하면_경고만_남기고_통과():
    inp, plan = plan_and_input()
    with patch.object(guardrail, "generate_json", side_effect=LLMError("down")):
        result = guardrail.check(GuardrailInput(planner_input=inp, plan=plan))

    assert result.verdict == Verdict.PASS
    assert rule_ids(result) == {"LLM_CHECK_SKIPPED"}


def test_Gemini_검사는_짧은_한도로_끊고_한_번_더_요청한다():
    inp, plan = plan_and_input()
    with patch.object(
        guardrail, "generate_json", side_effect=[LLMError("timeout"), NO_FINDINGS]
    ) as llm:
        result = guardrail.check(GuardrailInput(planner_input=inp, plan=plan))

    assert llm.call_count == 2
    assert llm.call_args.kwargs["timeout_ms"] == guardrail.REVIEW_TIMEOUT_MS
    assert llm.call_args.kwargs["light"] is True
    assert result.verdict == Verdict.PASS
    assert result.issues == []


@pytest.mark.parametrize(
    ("text", "rule"),
    [
        ("무조건 모을 수 있어요", "TEXT_FORBIDDEN"),
        ("남는 돈으로 비트코인을 사 보세요", "TEXT_SECURITIES"),
        ("매달 37만 원을 아껴요", "TEXT_NUMBERS"),
    ],
)
def test_시간_초과_대체에서도_규칙_검사는_한다(text, rule):
    inp, plan = plan_and_input()
    plan = plan.model_copy(update={"summary": text})
    with patch.object(guardrail, "generate_json") as llm:
        result = guardrail.rules_only(GuardrailInput(planner_input=inp, plan=plan))

    llm.assert_not_called()
    assert {rule, "LLM_CHECK_SKIPPED"} <= rule_ids(result)
    assert result.verdict == Verdict.REVISE  # 오케스트레이터가 고쳐 다시 검사하거나 막는다
    assert result.disclaimers == guardrail.DISCLAIMERS


def test_시간_초과_대체는_문제가_없으면_경고와_함께_통과():
    inp, plan = plan_and_input()

    result = guardrail.rules_only(GuardrailInput(planner_input=inp, plan=plan))

    assert result.verdict == Verdict.PASS
    assert rule_ids(result) == {"LLM_CHECK_SKIPPED"}
    assert "규칙 검사" in result.issues[0].message


def test_점검_기록은_통과한_규칙까지_모두_남긴다():
    inp, plan = plan_and_input()

    result, _ = check(inp, plan)

    assert [c.rule_id for c in result.checks] == [rule for rule, *_ in guardrail.CHECKS]
    assert {c.status for c in result.checks} == {"pass"}
    by_rule = {c.rule_id: c for c in result.checks}
    texts = guardrail.user_texts(GuardrailInput(planner_input=inp, plan=plan))
    assert by_rule["TEXT_FORBIDDEN"].checked == len(texts)
    assert by_rule["TEXT_FORBIDDEN"].group == "표현"
    assert by_rule["REF_EXISTS"].checked == len(plan.actions)
    amounts = sum(len(guardrail.AMOUNT.findall(t)) for _, t in texts)
    assert amounts > 0
    assert (by_rule["TEXT_NUMBERS"].checked, by_rule["TEXT_NUMBERS"].unit) == (amounts, "개")


def test_점검_기록에_걸린_규칙과_건너뛴_AI_검사를_표시한다():
    inp, plan = plan_and_input()
    plan = plan.model_copy(update={"summary": "무조건 모을 수 있어요"})

    result = guardrail.rules_only(GuardrailInput(planner_input=inp, plan=plan))

    status = {c.rule_id: c.status for c in result.checks}
    assert status["TEXT_FORBIDDEN"] == "error"
    assert status["TEXT_ADVICE_LLM"] == "skipped"
    assert status["TEXT_NUMBERS"] == "pass"


def test_숫자_규칙_목표_가능액과_예상_금액():
    inp, plan = plan_and_input()

    too_much, _ = check(inp, plan, monthly_saving_target=5_000_000)
    wrong_projection, _ = check(inp, plan, projected_amount=plan.projected_amount + 50_000)

    assert "NUM_TARGET_FEASIBLE" in rule_ids(too_much)
    assert "NUM_PROJECTION" in rule_ids(wrong_projection)


def test_근거_없는_행동은_오류():
    inp, plan = plan_and_input()
    actions = [a.model_dump() for a in plan.actions]
    actions[0]["ref_id"] = "UNKNOWN"
    bad = [PlanAction(**a) for a in actions]

    result, _ = check(inp, plan, actions=bad)

    assert "REF_EXISTS" in rule_ids(result)


def benefit(bid, eligibility):
    return Benefit(
        benefit_id=bid,
        name=f"{bid} 지원",
        provider="제주",
        benefit_type=BenefitType.HOUSING,
        eligibility=eligibility,
        estimated_monthly_value=100_000,
        conditions=["c"],
        unmet_conditions=[] if eligibility == Eligibility.ELIGIBLE else ["u"],
        source="s",
    )


def apply(order, ref_id):
    return PlanAction(
        order=order,
        action_type=ActionType.APPLY_BENEFIT,
        title=f"{ref_id} 지원 신청",
        detail="신청하세요",
        monthly_impact=100_000,
        ref_id=ref_id,
    )


def test_해당_없음_혜택_신청은_오류_확인_필요는_문구가_없으면_경고():
    benefits = [benefit("no", Eligibility.INELIGIBLE), benefit("maybe", Eligibility.NEEDS_CHECK)]
    inp, plan = plan_and_input(benefits=benefits)
    n = len(plan.actions)
    base = [a for a in plan.actions if a.action_type != ActionType.APPLY_BENEFIT]
    base = [a.model_copy(update={"order": i + 1}) for i, a in enumerate(base)]
    actions = [*base, apply(len(base) + 1, "no"), apply(len(base) + 2, "maybe")]
    assert n >= len(base)

    result, _ = check(inp, plan, actions=actions)

    by_rule = {i.rule_id: i.severity for i in result.issues}
    assert by_rule["BENEFIT_INELIGIBLE"] == "error"
    assert by_rule["BENEFIT_NEEDS_CHECK"] == "warning"


def test_사용자에게_보이는_생성_문장만_검사한다():
    inp, plan = plan_and_input()
    products = inp.products.model_copy(update={"recommendation_reason": "추천 이유"})
    inp = inp.model_copy(update={"products": products})

    paths = [p for p, _ in guardrail.user_texts(GuardrailInput(planner_input=inp, plan=plan))]

    assert paths[0] == "spending.summary"
    assert "products.recommendation_reason" in paths
    assert paths[-1] == "plan.summary"
    assert all(not p.startswith("benefits") for p in paths)  # 정책 원문은 생성 문장이 아님
