"""이번 달 할 일 → 캘린더 일정 (구글 캘린더 일정 추가 링크·.ics 파일은 화면이 만든다).

날짜 규칙 (12/5 결정). 모르는 날짜는 지어내지 않는다.
- 적금 가입·자동이체: 다음 급여일부터 매달, 추천 적금 기간만큼 반복
  (할 일 문장의 '월급날'과 같은 계산)
- 혜택 신청: 내일. 자격 확인이 필요하면 '자격 확인하기'로
- 지금 신청 기간이 아닌 혜택(다음 모집 대기): 다음 모집일을 모르니 일주일 뒤 '모집 공고 확인하기'
- 지출 줄이기·탐나는전: 한 달 뒤 '지난 한 달 실천 점검' 하나로 묶는다
"""

from datetime import date, timedelta

from agents.narration import product_label
from agents.schemas import (
    ActionType,
    CalendarEvent,
    Eligibility,
    PlanAction,
    PlannerInput,
)

CHECK_NOTICE_DAYS = 7  # 다음 모집 공고를 확인해 볼 날 (모집일이 아니다)
REVIEW_DAYS = 30  # 실천 점검


def events_of(
    inp: PlannerInput, actions: list[PlanAction], today: date | None = None
) -> list[CalendarEvent]:
    from agents.planner import next_payday  # planner 가 이 모듈을 쓴다

    today = today or date.today()
    tomorrow = today + timedelta(days=1)
    payday = next_payday(inp.profile.pay_day, today)
    products = {c.product_code: c for c in inp.products.candidates}
    benefits = {b.benefit_id: b for b in inp.benefits.benefits}
    events: list[CalendarEvent] = []
    habits: list[PlanAction] = []

    for a in actions:
        detail = _detail(a)
        if a.action_type == ActionType.OPEN_PRODUCT and (c := products.get(a.ref_id or "")):
            events.append(
                CalendarEvent(
                    action_order=a.order,
                    title=f"적금 넣는 날: {product_label(c.bank_name, c.product_name)}",
                    description=f"{a.title}\n{detail}",
                    date=payday,
                    repeat_months=c.save_term_months if c.save_term_months >= 2 else None,
                )
            )
        elif a.action_type == ActionType.APPLY_BENEFIT and (b := benefits.get(a.ref_id or "")):
            link = (f"\n공고: {b.detail_url}" if b.detail_url else "") + (
                f"\n신청 사이트: {b.apply_url}" if b.apply_url else ""
            )
            if b.application_note:
                title, when = f"{b.name} 모집 공고 확인하기", today + timedelta(CHECK_NOTICE_DAYS)
                note = f"\n지금은 신청 기간이 아니에요. {b.application_note}"
            elif b.eligibility == Eligibility.NEEDS_CHECK or a.conditional:
                title, when, note = f"{b.name} 자격 확인하기", tomorrow, ""
            else:
                title, when, note = f"{b.name} 신청하기", tomorrow, ""
            events.append(
                CalendarEvent(
                    action_order=a.order,
                    title=title,
                    description=f"{a.title}\n{detail}{note}{link}",
                    date=when,
                )
            )
        elif a.action_type in (ActionType.CUT_SPENDING, ActionType.USE_LOCAL_CURRENCY):
            habits.append(a)

    if habits:
        events.append(
            CalendarEvent(
                title="돈오름 지난 한 달 실천 점검",
                description="\n".join(f"- {a.title}" for a in habits),
                date=today + timedelta(REVIEW_DAYS),
            )
        )
    return events


def _detail(a: PlanAction) -> str:
    return f"{a.detail}\n근거: {a.basis}" if a.basis else a.detail
