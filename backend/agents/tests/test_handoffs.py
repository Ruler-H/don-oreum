"""에이전트 협업 기록(agents.handoffs)과 가드레일 금액 대조·체험(amount_matches·check_text)."""

from pathlib import Path

import pytest
from django.urls import reverse

from agents import guardrail, handoffs, resilience
from agents.narration import won
from agents.orchestrator import UserPlan
from agents.schemas import GuardrailInput, PlannerInput

SNAPSHOTS = Path(__file__).resolve().parent.parent / "snapshots"


def snapshot(user_id: str) -> UserPlan:
    raw = UserPlan.model_validate_json((SNAPSHOTS / f"{user_id}.json").read_text("utf-8"))
    return resilience.backfill(raw)


def guard_input(plan: UserPlan) -> GuardrailInput:
    return GuardrailInput(
        planner_input=PlannerInput(
            profile=plan.profile,
            goal=plan.plan.goal,
            spending=plan.spending,
            benefits=plan.benefits,
            products=plan.products,
            housing_loan=plan.plan.loan_option,
        ),
        plan=plan.plan,
    )


def test_협업_기록은_결과의_계산값을_단계_순서대로_옮긴다():
    plan = snapshot("u001")
    basis = plan.products.deposit_basis

    pairs = [(h.source, h.target) for h in plan.handoffs]
    assert pairs == [
        ("data", "spending"),
        ("data", "benefits"),
        ("spending", "products"),
        ("spending", "planner"),
        ("benefits", "planner"),
        ("products", "planner"),
        ("planner", "guardrail"),
        ("guardrail", "response"),
    ]
    to_products = plan.handoffs[2].detail
    assert won(basis.savings_capacity) in to_products and won(basis.deposit) in to_products
    assert plan.handoffs[-1].detail == "규칙 10개 통과"


def test_대출보증_시나리오는_혜택_판정에서_넘어간_것으로_밝힌다():
    plan = snapshot("u002")

    benefits = next(h for h in plan.handoffs if h.source == "benefits")
    assert "청년 전월세 대출보증 자격으로 대출보증 시나리오" in benefits.detail


def test_대체_결과를_쓴_단계와_건너뛴_AI_검사를_표시한다():
    plan = snapshot("u003")
    skipped = plan.guardrail.model_copy(
        update={
            "checks": [
                c.model_copy(update={"status": "skipped"}) if c.rule_id == "TEXT_ADVICE_LLM" else c
                for c in plan.guardrail.checks
            ]
        }
    )

    items = handoffs.of(
        plan.profile,
        plan.spending,
        plan.benefits,
        plan.products,
        plan.plan,
        skipped,
        degraded=["benefits"],
    )

    assert [h.fallback for h in items if h.source == "benefits"] == [True]
    assert "AI 문장 검사는 건너뜀" in items[-1].detail


def test_직접_입력_지출이면_거래_내역_집계_줄은_없다():
    plan = snapshot("u001")
    spending = plan.spending.model_copy(update={"transactions_known": False})

    items = handoffs.of(
        plan.profile, spending, plan.benefits, plan.products, plan.plan, plan.guardrail
    )

    assert ("data", "spending") not in [(h.source, h.target) for h in items]
    assert next(h for h in items if h.target == "planner").label == "줄일 곳"


def test_문장_속_금액마다_맞춰_본_계산값을_남긴다():
    plan = snapshot("u001")
    inp = guard_input(plan)

    matches = guardrail.amount_matches(inp, guardrail.user_texts(inp))
    by_amount = {m.amount: m.source for m in matches}

    assert by_amount[won(plan.spending.savings_capacity)] == "지출 분석 · 저축 여력"
    assert (
        by_amount[won(plan.spending.top_reducible_total)]
        == "지출 분석 · 새는 돈 TOP 3 줄일 돈 합계"
    )
    assert by_amount[won(plan.products.monthly_deposit)] == "적금 비교 · 월 납입액"
    assert len(matches) == len(by_amount)  # 금액마다 한 번
    # 검사 결과에도 담긴다
    assert guardrail.check(inp, use_llm=False).amounts == matches


@pytest.mark.parametrize(
    ("text", "rule", "found"),
    [
        ("이 적금은 무조건 원금 보장돼요", "TEXT_FORBIDDEN", "무조건"),
        ("이 상품은 수익이 보장돼요", "TEXT_FORBIDDEN", "수익이 보장"),
        ("남는 돈으로 비트코인을 사 보세요", "TEXT_SECURITIES", "비트코인"),
        ("궁금하면 010-1234-5678 로 연락 주세요", "PRIVACY_PII", "010-1234-5678"),
    ],
)
def test_체험_문장은_규칙에_걸린_표현을_알려_준다(text, rule, found):
    result = guardrail.check_text(text)

    assert result.passed is False
    failed = [r for r in result.rules if not r.passed]
    assert [(r.rule_id, r.found) for r in failed] == [(rule, found)]


def test_문제없는_체험_문장은_통과():
    result = guardrail.check_text("매달 30만 원씩 적금에 넣으면 1년 뒤 360만 원이 모여요")

    assert result.passed is True
    assert len(result.rules) == 3


def test_POST_guardrail_check_text(client):
    url = reverse("api-1.0.0:guardrail-check-text")

    ok = client.post(url, {"text": "수익이 보장돼요"}, content_type="application/json")
    too_long = client.post(url, {"text": "가" * 301}, content_type="application/json")
    empty = client.post(url, {"text": ""}, content_type="application/json")

    assert ok.status_code == 200
    assert ok.json()["passed"] is False
    assert (too_long.status_code, empty.status_code) == (422, 422)


def test_예전_저장_결과에도_온통청년_상세_링크를_채운다():
    saved = UserPlan.model_validate_json((SNAPSHOTS / "u001.json").read_text("utf-8"))
    # 예전 저장 결과 모양: 상세 링크가 없다
    raw = saved.model_copy(
        update={
            "benefits": saved.benefits.model_copy(
                update={
                    "benefits": [
                        b.model_copy(update={"detail_url": None}) for b in saved.benefits.benefits
                    ]
                }
            )
        }
    )

    filled = resilience.backfill(raw)

    assert all(
        str(b.detail_url).startswith("https://www.youthcenter.go.kr/")
        for b in filled.benefits.benefits
    )
