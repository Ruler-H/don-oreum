"""질문 칩: 결과 값으로만 답하고, 가드레일 규칙에 걸린 답은 뺀다."""

from pathlib import Path

from agents import guardrail, questions, resilience
from agents.orchestrator import UserPlan

SNAPSHOTS = Path(__file__).resolve().parent.parent / "snapshots"


def _plan(user_id: str = "u001") -> UserPlan:
    return UserPlan.model_validate_json((SNAPSHOTS / f"{user_id}.json").read_text("utf-8"))


def _ask(plan: UserPlan):
    return questions.of(
        plan.profile, plan.spending, plan.benefits, plan.products, plan.plan, plan.guardrail
    )


def _with_policy_note(plan: UserPlan, note: str) -> UserPlan:
    option = plan.products.policy_option.model_copy(
        update={"open_now": False, "application_note": note}
    )
    return plan.model_copy(
        update={"products": plan.products.model_copy(update={"policy_option": option})}
    )


def test_정해진_질문에_결과_값으로_답한다():
    plan = _plan()

    asked = _ask(plan)

    assert [q.question_id for q in asked] == [
        "why_product",
        "why_amount",
        "leaks",
        "policy_saving",
        "benefits",
        "check",
    ]
    by_id = {q.question_id: q for q in asked}
    basis = plan.products.deposit_basis
    amount = " ".join(by_id["why_amount"].answer)
    assert "59만 원" in amount and "84만 원" in amount  # 월 납입액·필요 금액 (계산값)
    assert basis.limited_by == "capacity" and "모을 수 있는 만큼" in amount
    assert "금감원 공시 2026년 11월 기준" in " ".join(by_id["why_product"].answer)
    assert by_id["policy_saving"].question == "청년미래적금이랑 뭐가 달라요?"


def test_모든_답이_가드레일_문장_규칙과_금액_검사를_통과한다():
    for user_id in ("u001", "u002", "u003"):
        plan = _plan(user_id)
        asked = _ask(plan)
        inp = questions.GuardrailInput(
            planner_input=questions.PlannerInput(
                profile=plan.profile,
                goal=plan.plan.goal,
                spending=plan.spending,
                benefits=plan.benefits,
                products=plan.products,
                housing_loan=plan.plan.loan_option,
            ),
            plan=plan.plan,
        )
        texts = [(q.question_id, line) for q in asked for line in q.answer]

        assert len(asked) == 6
        assert guardrail.answer_issues(inp, texts) == []


def test_금지_표현이나_계산값에_없는_금액이_들어간_답은_통째로_뺀다():
    forbidden = _with_policy_note(_plan(), "다음 모집 때 넣으면 원금이 무조건 보장돼요.")
    invented = _with_policy_note(_plan(), "다음 모집 때는 999만 원을 더 받아요.")

    for plan in (forbidden, invented):
        ids = [q.question_id for q in _ask(plan)]
        assert "policy_saving" not in ids
        assert "why_product" in ids  # 다른 질문은 그대로


def test_계획을_막았으면_질문도_없다():
    plan = _plan()
    blocked = plan.model_copy(
        update={"guardrail": plan.guardrail.model_copy(update={"verdict": "block"})}
    )

    assert _ask(blocked) == []


def test_지출_정보_없이_가정한_계획이면_새는_돈은_찾지_않았다고_답한다():
    plan = _plan()
    assumed = plan.model_copy(
        update={
            "spending": plan.spending.model_copy(
                update={
                    "transactions_known": False,
                    "capacity_assumption": "월 소득의 절반 (가정)",
                    "leaks": [],
                }
            )
        }
    )

    [leaks] = [q for q in _ask(assumed) if q.question_id == "leaks"]
    assert leaks.answer[0] == "지출 정보가 없어 새는 돈은 찾지 않았어요."


def test_예전_저장_결과에도_질문을_채운다():
    plan = _plan().model_copy(update={"questions": []})

    assert len(resilience.backfill(plan).questions) == 6
