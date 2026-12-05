"""할 일 → 캘린더 일정 (agents.reminders). 모르는 날짜는 지어내지 않는다."""

from datetime import date, timedelta

from agents import reminders
from agents.llm import LLMError
from agents.schemas import ActionType, Eligibility
from agents.tests.test_planner import _benefit, planner_input, run
from agents.tests.test_whatif import snapshot

TODAY = date(2026, 12, 5)


def plan_with(*benefits):
    inp = planner_input(benefits=list(benefits))
    plan, _ = run(inp, LLMError("x"), LLMError("x"))  # 템플릿 문장 (일정은 문장과 무관)
    return inp, plan


def test_적금은_다음_급여일부터_적금_기간만큼_매달():
    inp, plan = plan_with()

    [saving, *_] = reminders.events_of(inp, plan.actions, today=TODAY)

    assert saving.action_order == 1
    assert saving.title == "적금 넣는 날: 카카오뱅크 AI 목표적금"
    assert saving.date == date(2026, 12, inp.profile.pay_day)  # 하늘 급여일 25일
    assert saving.repeat_months == 12
    assert plan.actions[0].title in saving.description


def test_혜택은_내일_신청하거나_자격을_확인한다():
    inp, plan = plan_with(
        _benefit("sure", Eligibility.ELIGIBLE), _benefit("maybe", Eligibility.NEEDS_CHECK)
    )

    events = reminders.events_of(inp, plan.actions, today=TODAY)
    titles = {e.title: e.date for e in events}

    assert titles["sure 지원 신청하기"] == TODAY + timedelta(days=1)
    assert titles["maybe 지원 자격 확인하기"] == TODAY + timedelta(days=1)


def test_신청_기간이_아니면_모집일을_지어내지_않고_공고_확인_일정():
    closed = _benefit("future", Eligibility.ELIGIBLE).model_copy(
        update={"application_note": "다음 모집 공고를 기다려 주세요"}
    )
    inp, plan = plan_with(closed)

    [event] = [
        e for e in reminders.events_of(inp, plan.actions, today=TODAY) if "future" in e.title
    ]

    assert event.title == "future 지원 모집 공고 확인하기"
    assert event.date == TODAY + timedelta(days=reminders.CHECK_NOTICE_DAYS)
    assert "지금은 신청 기간이 아니에요" in event.description


def test_지출_줄이기는_한_달_뒤_점검_하나로_묶는다():
    inp, plan = plan_with()
    cuts = [a.title for a in plan.actions if a.action_type == ActionType.CUT_SPENDING]

    review = reminders.events_of(inp, plan.actions, today=TODAY)[-1]

    assert review.action_order is None
    assert review.date == TODAY + timedelta(days=reminders.REVIEW_DAYS)
    assert all(f"- {t}" in review.description for t in cuts)


def test_계획과_저장_결과에_일정을_담는다():
    _, plan = plan_with()
    assert plan.calendar[0].title.startswith("적금 넣는 날")

    stored = snapshot("u002")
    assert stored.plan.calendar[0].date >= date.today()  # 저장 결과도 오늘 기준으로 다시 만든다
