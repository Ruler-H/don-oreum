"""플래너 에이전트 테스트. Gemini 는 mock 한다."""

from datetime import date
from unittest.mock import patch

import pytest

from agents import planner
from agents.calculator import after_tax, savings_interest
from agents.llm import LLMError
from agents.narration import product_label
from agents.planner import ActionText, PlanNarrative
from agents.schemas import (
    ActionType,
    Benefit,
    BenefitSearchResult,
    BenefitType,
    Eligibility,
    PlannerInput,
    PreferentialCondition,
    ProductCandidate,
    ProductComparison,
    SavingsGoal,
)
from agents.tests.test_spending import LEAKS, PROFILE, SUMMARY

GOAL = SavingsGoal(description="1년 비상금 1,000만 원", target_amount=10_000_000, months=12)


def candidate(deposit=590_000, rate=5.0):
    interest = after_tax(savings_interest(deposit, 12, rate, "단리"))
    return ProductCandidate(
        fin_co_no="0010001",
        product_code="KAKAO",
        bank_name="카카오뱅크",
        product_name="AI 목표적금",
        save_term_months=12,
        rate_type="단리",
        base_rate=3.0,
        max_rate=5.0,
        expected_rate=rate,
        monthly_deposit=deposit,
        expected_after_tax_interest=interest,
        expected_maturity_amount=deposit * 12 + interest,
    )


def planner_input(deposit=590_000, goal=GOAL, benefits=()):
    spending_analysis = __import__("agents.spending", fromlist=["x"]).numbers_only(SUMMARY, LEAKS)
    products = ProductComparison(
        monthly_deposit=deposit,
        term_months=12,
        candidates=[candidate(deposit)] if deposit else [],
        recommended_product_code="KAKAO" if deposit else None,
    )
    return PlannerInput(
        profile=PROFILE,
        goal=goal,
        spending=spending_analysis,
        benefits=BenefitSearchResult(user_id="u001", benefits=list(benefits)),
        products=products,
    )


def narrative(n_actions, summary="매달 {target} 모으면 {projected}"):
    return PlanNarrative(
        actions=[
            ActionText(order=1, title="적금 가입", detail="{payday}부터 {deposit}씩"),
            *[
                ActionText(order=i, title="줄이기", detail="매달 {saving} 아껴요")
                for i in range(2, n_actions + 1)
            ],
        ],
        summary=summary,
    )


def run(inp, *responses):
    with patch.object(planner, "generate_json", side_effect=list(responses)) as llm:
        return planner.make_plan(inp), llm


def test_먼저_저축하고_새는_돈은_아끼는_금액_큰_순으로_줄인다():
    plan, _ = run(planner_input(), narrative(4))

    assert [a.action_type for a in plan.actions] == [
        ActionType.OPEN_PRODUCT,
        ActionType.CUT_SPENDING,
        ActionType.CUT_SPENDING,
        ActionType.CUT_SPENDING,
    ]
    assert [a.monthly_impact for a in plan.actions] == [590_000, 167_000, 83_000, 21_000]
    assert [a.ref_id for a in plan.actions][:2] == ["KAKAO", "delivery"]


def test_예상_금액과_목표까지_개월은_계산기로_구한다():
    plan, _ = run(planner_input(), narrative(4))

    assert plan.monthly_saving_target == 590_000
    assert plan.projected_amount == candidate().expected_maturity_amount
    assert plan.achieves_goal is False
    # 59만 원씩 5% 단리로 1,000만 원이 넘는 첫 달
    assert plan.months_to_goal == 17
    assert (
        planner._saved(590_000, 16, 5.0, "단리")
        < 10_000_000
        <= planner._saved(590_000, 17, 5.0, "단리")
    )


def test_지금_속도는_저축_여력만_이자_없이_모을_때_개월이다():
    inp = planner_input()
    plan, _ = run(inp, narrative(4))

    capacity = inp.spending.savings_capacity
    assert plan.current_monthly_saving == capacity
    expected = -(-inp.goal.target_amount // capacity)  # 올림 나눗셈
    assert plan.current_pace_months == expected


def test_저축_여력이_없으면_지금_속도로는_못_닿는다():
    inp = planner_input()
    spending = inp.spending.model_copy(update={"savings_capacity": -10_000})
    plan, _ = run(inp.model_copy(update={"spending": spending}), narrative(4))

    assert plan.current_pace_months is None


def test_문장의_숫자는_코드가_채운다():
    plan, _ = run(planner_input(), narrative(4))

    assert plan.ai_explained is True
    assert plan.actions[0].detail.endswith("59만 원씩")
    assert plan.actions[1].detail == "매달 16만 7,000원 아껴요"
    assert plan.summary == "매달 59만 원 모으면 724만 2,230원"


def test_규칙을_어기면_다시_쓰게_하고_그래도_틀리면_템플릿():
    bad = narrative(4, summary="매달 59만 원 모아요 {target} {projected}")

    plan, llm = run(planner_input(), bad, bad)

    assert llm.call_count == 2
    assert "규칙을 어겼다" in llm.call_args_list[1].args[0]
    assert plan.ai_explained is False
    assert plan.actions[0].title.endswith("자동이체 걸기")
    expected = "목표까지 275만 7,770원이 부족해서, 이대로면 목표 금액까지 총 17개월이 걸려요."
    assert expected in plan.summary


@pytest.mark.parametrize(
    "bad",
    [
        narrative(3),  # 행동 4개인데 3개만
        PlanNarrative(  # 줄이기 행동에 {saving} 없음
            actions=[
                ActionText(order=1, title="t", detail="{deposit}"),
                *[ActionText(order=i, title="t", detail="줄여요") for i in (2, 3, 4)],
            ],
            summary="{target} {projected}",
        ),
    ],
)
def test_행동_순서나_필수_금액이_빠지면_템플릿(bad):
    plan, _ = run(planner_input(), bad, bad)

    assert plan.ai_explained is False


def test_Gemini_가_실패해도_계획은_나온다():
    plan, _ = run(planner_input(), LLMError("down"), LLMError("down"))

    assert plan.ai_explained is False
    assert len(plan.actions) == 4


def test_목표를_이루면_달성으로_표시한다():
    goal = SavingsGoal(description="첫 적금", target_amount=3_600_000, months=12)

    plan, _ = run(planner_input(deposit=300_000, goal=goal), LLMError("x"), LLMError("x"))

    assert plan.achieves_goal is True
    assert plan.months_to_goal == 12
    assert "목표 360만 원을 이룰 수 있어요." in plan.summary


def test_혜택은_적금_다음_순서로_넣고_미충족_혜택은_뺀다():
    def benefit(bid, eligibility):
        return Benefit(
            benefit_id=bid,
            name=f"{bid} 지원",
            provider="제주특별자치도",
            benefit_type=BenefitType.HOUSING,
            eligibility=eligibility,
            estimated_monthly_value=100_000,
            conditions=["제주 거주"],
            unmet_conditions=[] if eligibility == Eligibility.ELIGIBLE else ["소득 확인"],
            source="테스트",
        )

    inp = planner_input(
        benefits=[benefit("rent", Eligibility.ELIGIBLE), benefit("no", Eligibility.INELIGIBLE)]
    )

    plan, _ = run(inp, LLMError("x"), LLMError("x"))

    assert [a.action_type for a in plan.actions][:2] == [
        ActionType.OPEN_PRODUCT,
        ActionType.APPLY_BENEFIT,
    ]
    assert "no" not in [a.ref_id for a in plan.actions]


def test_자격이_확인된_정부_매칭_적금은_금액_없이_첫_행동으로_넣는다():
    def matching(bid, eligibility):
        return Benefit(
            benefit_id=bid,
            name="청년미래적금",
            provider="금융위원회",
            benefit_type=BenefitType.ASSET_MATCHING,
            eligibility=eligibility,
            estimated_monthly_value=0,
            conditions=["총급여 7,500만원 이하", "가구 중위소득 200% 이하"],
            unmet_conditions=[] if eligibility == Eligibility.ELIGIBLE else ["소득 확인"],
            source="테스트",
        )

    inp = planner_input(
        benefits=[
            matching("future", Eligibility.ELIGIBLE),
            matching("leap", Eligibility.ELIGIBLE),
            matching("maybe", Eligibility.NEEDS_CHECK),
        ]
    )

    plan, _ = run(inp, LLMError("x"), LLMError("x"))

    first = plan.actions[0]
    assert (first.action_type, first.ref_id, first.monthly_impact) == (
        ActionType.APPLY_BENEFIT,
        "future",
        0,
    )
    assert first.title == "청년미래적금부터 가입 신청하기"
    assert plan.actions[1].action_type == ActionType.OPEN_PRODUCT
    # 매칭 저축은 하나만, 자격 확인 전이고 금액도 없는 매칭 상품은 넣지 않는다
    refs = [a.ref_id for a in plan.actions]
    assert "leap" not in refs and "maybe" not in refs
    # 금액이 없으므로 예상 금액은 그대로
    baseline, _ = run(planner_input(), LLMError("x"), LLMError("x"))
    assert plan.projected_amount == baseline.projected_amount


def test_신청_기간이_지난_정부_매칭_적금은_적금_뒤에_다음_모집_행동으로_넣고_더_받는_금액을_쓴다():
    from agents import policy_savings

    benefit = Benefit(
        benefit_id=policy_savings.FUTURE_SAVINGS.policy_id,
        name="청년미래적금",
        provider="금융위원회",
        benefit_type=BenefitType.ASSET_MATCHING,
        eligibility=Eligibility.ELIGIBLE,
        estimated_monthly_value=0,
        conditions=["총급여 7,500만원 이하"],
        source="테스트",
        application_note=policy_savings.application_note(
            policy_savings.FUTURE_SAVINGS.policy_id, date(2026, 12, 2)
        ),
    )
    inp = planner_input(deposit=300_000, benefits=[benefit])
    products = policy_savings.attach(inp.products, inp.benefits, inp.goal, date(2026, 12, 2))
    inp = inp.model_copy(update={"products": products})

    plan, _ = run(inp, LLMError("x"), LLMError("x"))

    assert [a.action_type for a in plan.actions][:2] == [
        ActionType.OPEN_PRODUCT,
        ActionType.APPLY_BENEFIT,
    ]
    matching = plan.actions[1]
    assert matching.title == "청년미래적금 다음 모집 때 신청하기"
    assert matching.monthly_impact == 0
    assert "77만 6,200원 더 받을 것으로 예상돼요" in matching.detail
    assert "신청 기간이 아니라 이번 달은 적금에 먼저" in matching.detail


def test_추천_상품이_없으면_적금_행동_없이_지출만_줄인다():
    plan, _ = run(planner_input(deposit=0), LLMError("x"), LLMError("x"))

    assert all(a.action_type == ActionType.CUT_SPENDING for a in plan.actions)
    assert plan.projected_amount == 0
    assert plan.months_to_goal is None


def test_가드레일_지적은_프롬프트에_넣는다():
    from agents.schemas import GuardrailIssue, Severity

    issue = GuardrailIssue(rule_id="NUM_X", severity=Severity.ERROR, path="plan", message="고쳐")
    inp = planner_input().model_copy(update={"revision_feedback": [issue]})

    _, llm = run(inp, narrative(4))

    assert "NUM_X: 고쳐" in llm.call_args.args[0]


@pytest.mark.parametrize(
    ("pay_day", "today", "expected"),
    [
        (25, date(2026, 12, 1), date(2026, 12, 25)),
        (10, date(2026, 12, 11), date(2027, 1, 10)),
        (31, date(2026, 11, 5), date(2026, 11, 30)),  # 11월은 30일까지
        (1, date(2026, 12, 1), date(2026, 12, 1)),
    ],
)
def test_다음_급여일(pay_day, today, expected):
    assert planner.next_payday(pay_day, today) == expected


def test_목표_기간이_적금_기간보다_길면_만기_뒤_돈은_이자_없이_원금만_센다():
    # 36개월 적금, 목표 48개월: 이자는 36개월 만기에 한 번, 37~48개월은 원금만
    term_only = planner._saved(500_000, 36, 4.0, "단리")
    longer = planner._saved(500_000, 48, 4.0, "단리", term=36)

    assert longer == term_only + 500_000 * 12
    assert longer < planner._saved(500_000, 48, 4.0, "단리")  # 48개월 상품인 척하면 더 많아 보임
    # 만기 전에는 원금만 (중도해지 이자는 세지 않는다)
    assert planner._saved(500_000, 11, 4.0, "단리", term=12) == 500_000 * 11


def _benefit(bid, eligibility):
    return Benefit(
        benefit_id=bid,
        name=f"{bid} 지원",
        provider="제주특별자치도",
        benefit_type=BenefitType.HOUSING,
        eligibility=eligibility,
        estimated_monthly_value=300_000,
        conditions=["제주 거주"],
        unmet_conditions=[] if eligibility == Eligibility.ELIGIBLE else ["소득 확인"],
        source="테스트",
    )


def test_자격_확인_필요_혜택은_조건부_금액으로_표시한다():
    inp = planner_input(
        benefits=[
            _benefit("sure", Eligibility.ELIGIBLE),
            _benefit("maybe", Eligibility.NEEDS_CHECK),
        ]
    )

    plan, _ = run(inp, LLMError("x"), LLMError("x"))

    by_ref = {a.ref_id: a for a in plan.actions}
    assert by_ref["sure"].conditional is False
    assert by_ref["maybe"].conditional is True
    assert "자격이 될 때" in by_ref["maybe"].detail
    # 저축 목표는 혜택을 더하지 않는다 (확정 금액이 아니므로)
    assert plan.monthly_saving_target == 590_000


@pytest.mark.parametrize(
    "summary",
    [
        "매달 {target} 모으면 {projected}. 목표까지 {months_to_goal}이 더 걸려요.",
        "매달 {target} 모으면 {projected}. 완전히 이루려면 {months_to_goal}이 더 필요해요.",
    ],
)
def test_목표까지_개월을_추가_기간처럼_쓰면_다시_쓰게_한다(summary):
    good = narrative(4, "매달 {target} 모으면 {projected}. 목표까지 총 {months_to_goal}이 걸려요.")

    plan, llm = run(planner_input(), narrative(4, summary), good)

    assert llm.call_count == 2
    assert "{months_to_goal} 은 목표까지 걸리는 전체 기간" in llm.call_args.args[0]
    assert "총 17개월" in plan.summary


def test_상품_이름이_은행_이름으로_시작하면_은행_이름을_두_번_쓰지_않는다():
    assert product_label("카카오뱅크", "카카오뱅크 AI 목표적금") == "카카오뱅크 AI 목표적금"
    label = product_label("케이뱅크", "주거래우대 자유적금")
    assert label == "케이뱅크 주거래우대 자유적금"


def test_계좌를_옮겨야_하는_우대_조건은_플래너에_옮기면_충족이라고_알린다():
    c = candidate().model_copy(
        update={
            "preferential_conditions": [
                PreferentialCondition(
                    text="급여이체", rate_bonus=0.6, achievable=True, requires_switch=True
                ),
                PreferentialCondition(text="마케팅 동의", rate_bonus=0.1, achievable=True),
            ]
        }
    )

    met = planner._met_conditions(c)

    assert "급여이체 (급여 계좌·카드를 이 은행으로 옮기면 충족" in met
    assert met.endswith("마케팅 동의")


def _loan(eligibility=Eligibility.ELIGIBLE, name="청년 전월세 대출보증"):
    return Benefit(
        benefit_id="loan",
        name=name,
        provider="금융위원회",
        benefit_type=BenefitType.LOAN,
        eligibility=eligibility,
        estimated_monthly_value=0,
        conditions=["만 19~34세 무주택 청년"],
        unmet_conditions=[] if eligibility == Eligibility.ELIGIBLE else ["보증금 조건 확인"],
        source="테스트",
    )


JEONSE = SavingsGoal(description="2년 뒤 전세 보증금 마련", target_amount=30_000_000, months=24)


def test_보증금_목표를_못_이루면_전세_대출보증을_반영해_직접_모을_돈과_기간을_다시_계산한다():
    plan, _ = run(
        planner_input(deposit=610_000, goal=JEONSE, benefits=[_loan()]),
        LLMError("x"),
        LLMError("x"),
    )

    loan = plan.loan_option
    assert loan is not None
    assert (loan.loan_amount, loan.own_amount) == (24_000_000, 6_000_000)
    assert loan.months_to_own == 10 and loan.within_goal is True
    action = plan.actions[1]
    assert (action.action_type, action.ref_id, action.monthly_impact) == (
        ActionType.APPLY_BENEFIT,
        "loan",
        0,
    )
    assert action.title == "청년 전월세 대출보증으로 보증금 일부 마련하기"
    assert "직접 모을 돈은 600만 원" in action.detail
    assert "청년 전월세 대출보증으로 2,400만 원을 빌리면 직접 모을 돈은 600만 원" in plan.summary
    # 원래 계산(대출 없이 목표까지)은 그대로 둔다
    assert plan.achieves_goal is False


@pytest.mark.parametrize(
    ("goal", "benefits", "deposit"),
    [
        (GOAL, [_loan()], 590_000),  # 보증금 목표가 아님
        (JEONSE, [_loan(Eligibility.NEEDS_CHECK)], 610_000),  # 자격 확인 전
        (JEONSE, [_loan(name="청년전용 보증부 월세대출")], 610_000),  # 월세 대출
        (JEONSE, [_loan()], 1_300_000),  # 대출 없이도 목표를 이룸
    ],
)
def test_대출보증_반영은_보증금_목표이고_자격이_되고_목표에_못_미칠_때만(goal, benefits, deposit):
    plan, _ = run(
        planner_input(deposit=deposit, goal=goal, benefits=benefits), LLMError("x"), LLMError("x")
    )

    assert plan.loan_option is None
    assert "loan" not in [a.ref_id for a in plan.actions]


def test_대출보증_결과가_있으면_요약에_직접_모을_돈을_꼭_쓴다():
    inp = planner_input(deposit=610_000, goal=JEONSE, benefits=[_loan()])
    recommended = candidate(610_000)
    loan = planner._housing_loan(inp, 610_000, recommended.expected_rate, "단리", 12)
    drafts = planner._drafts(inp, recommended, loan)
    texts = [
        ActionText(order=i + 1, title="t", detail=" ".join(f"{{{k}}}" for k in d.required))
        for i, d in enumerate(drafts)
    ]
    without = PlanNarrative(actions=texts, summary="매달 {target}, {projected}")
    with_own = PlanNarrative(actions=texts, summary="매달 {target}, {projected}, {own_amount}")

    plan, llm = run(inp, without, with_own)

    assert llm.call_count == 2  # 첫 답은 {own_amount} 가 없어 다시 요청
    assert plan.ai_explained is True
    assert plan.summary.endswith("600만 원")
