"""오케스트레이터 판단 기록: 이번 결과에서 켜고 끈 갈래를 결과 값으로 만든다."""

from pathlib import Path

from agents import decisions, resilience
from agents.orchestrator import UserPlan

SNAPSHOTS = Path(__file__).resolve().parent.parent / "snapshots"


def _plan(user_id: str) -> UserPlan:
    return UserPlan.model_validate_json((SNAPSHOTS / f"{user_id}.json").read_text("utf-8"))


def _made(plan: UserPlan, **kw):
    options = {"revisions": plan.revisions, "degraded": plan.degraded} | kw
    found = decisions.of(
        plan.profile,
        plan.spending,
        plan.benefits,
        plan.products,
        plan.plan,
        plan.guardrail,
        **options,
    )
    return {d.decision_id: d for d in found}


def test_결과에_따라_갈래를_켜고_끈다():
    haneul, eunbyeol = _made(_plan("u001")), _made(_plan("u002"))

    # 은별만 전세 보증금 목표에 대출보증 자격 → 대출 시나리오
    assert eunbyeol["loan"].taken and not haneul["loan"].taken
    assert "2,400만 원은 대출" in eunbyeol["loan"].action
    # 하늘은 모을 수 있는 돈이 목표에 모자라 기간을 다시 계산, 은별은 필요한 만큼
    assert haneul["deposit"].taken and not eunbyeol["deposit"].taken
    # 세 사람 모두 거래 내역·제주 거주·청년미래적금 자격
    for made in (haneul, eunbyeol):
        assert made["spending_source"].taken
        assert made["local_currency"].taken
        assert made["policy_saving"].taken
        assert not made["revision"].taken and not made["fallback"].taken


def test_재작성과_대체_결과를_기록한다():
    made = _made(_plan("u001"), revisions=1, degraded=["spending"])

    assert made["revision"].taken
    assert "다시 쓰게" in made["revision"].action
    assert made["fallback"].taken and made["fallback"].agent is None
    assert made["fallback"].condition == "지출 분석이 시간 안에 끝나지 않음"


def test_지출_정보가_없으면_새는_돈_찾기를_건너뛴다():
    plan = _plan("u003")
    assumed = plan.model_copy(
        update={
            "spending": plan.spending.model_copy(
                update={"transactions_known": False, "capacity_assumption": "월 소득의 절반 (가정)"}
            )
        }
    )

    source = _made(assumed)["spending_source"]
    assert not source.taken
    assert source.action == "저축 여력을 월 소득의 절반으로 가정하고 새는 돈 찾기는 건너뜀"


def test_예전_저장_결과에도_판단_기록을_채운다():
    plan = _plan("u002").model_copy(update={"decisions": []})

    assert len(resilience.backfill(plan).decisions) == 7
