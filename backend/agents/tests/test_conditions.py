"""우대 조건 규칙 판정 테스트."""

from datetime import date

import pytest

from agents import conditions
from agents.schemas import (
    ConditionType,
    ExtractedCondition,
    SavingConditions,
    SpendingAnalysis,
)
from agents.tests.test_spending import PROFILE  # 하늘, 26세

T = ConditionType


def spending(income=2_300_000, card=300_000, auto_debits=2):
    return SpendingAnalysis(
        user_id="u001",
        period_start=date(2026, 9, 1),
        period_end=date(2026, 11, 30),
        monthly_income=income,
        monthly_spending=income,
        savings_capacity=0,
        category_breakdown=[],
        leaks=[],
        monthly_card_spending=card,
        auto_debit_count=auto_debits,
    )


def c(kind, bonus=0.5, **kwargs):
    return ExtractedCondition(
        condition_type=kind, description=f"{kind} 조건", rate_bonus=bonus, **kwargs
    )


@pytest.mark.parametrize(
    ("condition", "data", "expected"),
    [
        # 급여 이체: 월 급여가 기준 이상이면 충족
        (c(T.SALARY_TRANSFER, required_amount=500_000), spending(), True),
        (c(T.SALARY_TRANSFER, required_amount=2_500_000), spending(), False),
        (c(T.SALARY_TRANSFER), spending(), True),
        # 카드 실적: 지금 카드 사용액이 기준 이상이면 충족, 기준을 모르면 판단 불가
        (c(T.CARD_USAGE, required_amount=300_000), spending(card=300_000), True),
        (c(T.CARD_USAGE, required_amount=500_000), spending(card=300_000), False),
        (c(T.CARD_USAGE), spending(), None),
        # 공과금 자동이체 건수
        (c(T.UTILITY_AUTO_DEBIT, required_count=2), spending(auto_debits=2), True),
        (c(T.UTILITY_AUTO_DEBIT, required_count=3), spending(auto_debits=2), False),
        (c(T.UTILITY_AUTO_DEBIT), spending(auto_debits=0), False),
        # 나이
        (c(T.AGE, min_age=19, max_age=34), spending(), True),
        (c(T.AGE, max_age=17), spending(), False),
        # 가입·설정만으로 채우는 조건
        (c(T.MARKETING_CONSENT), spending(), True),
        (c(T.SAVINGS_AUTO_TRANSFER), spending(), True),
        (c(T.NON_FACE_TO_FACE), spending(), True),
        (c(T.DEPOSIT_KEEPING), spending(), True),
        # 데이터로 알 수 없는 조건
        (c(T.FIRST_CUSTOMER), spending(), None),
        (c(T.EVENT), spending(), None),
        (c(T.OTHER), spending(), None),
    ],
)
def test_조건_유형별로_사용자_데이터로_판정한다(condition, data, expected):
    assert conditions.judge(condition, PROFILE, data).achievable is expected


def test_판정_근거에_사용자_수치를_적는다():
    note = conditions.judge(
        c(T.CARD_USAGE, required_amount=500_000), PROFILE, spending(card=300_000)
    ).note

    assert note == "월 카드 사용 30만 원이 기준 50만 원보다 적음"


def saving(conds, max_total_bonus=None):
    return SavingConditions(
        fin_co_no="0010001",
        product_code="A",
        conditions=conds,
        max_total_bonus=max_total_bonus,
    )


def test_충족_가능한_우대만_더하고_중복_불가_그룹은_가장_큰_것_하나():
    s = saving(
        [
            c(T.SALARY_TRANSFER, 1.0, exclusive_group="salary"),
            c(T.OTHER, 1.0, exclusive_group="salary"),  # 판단 불가 → 제외
            c(T.MARKETING_CONSENT, 0.2, exclusive_group="consent"),
            c(T.NON_FACE_TO_FACE, 0.3, exclusive_group="consent"),
            c(T.CARD_USAGE, 0.5, required_amount=1_000_000),  # 미달
            c(T.SAVINGS_AUTO_TRANSFER, 0.1),
        ]
    )
    judged = conditions.evaluate(s, PROFILE, spending())

    assert conditions.achievable_bonus(s, judged) == pytest.approx(1.0 + 0.3 + 0.1)


def test_우대_합계_상한을_넘지_않는다():
    s = saving([c(T.MARKETING_CONSENT, 1.0), c(T.SAVINGS_AUTO_TRANSFER, 1.0)], max_total_bonus=1.5)

    assert conditions.achievable_bonus(s, conditions.evaluate(s, PROFILE, spending())) == 1.5


def test_모든_조건을_채웠을_때_우대_합은_공시_차와_비교하는_검증값():
    s = saving(
        [
            c(T.SALARY_TRANSFER, 1.0, exclusive_group="g"),
            c(T.OTHER, 1.0, exclusive_group="g"),
            c(T.EVENT, 0.5),
        ]
    )

    assert conditions.max_possible_bonus(s) == 1.5


def test_구조화_데이터가_없으면_조건도_우대도_없다():
    assert conditions.evaluate(None, PROFILE, spending()) == []
    assert conditions.achievable_bonus(None, []) == 0.0


def test_대체_경로는_합이_큰_경로_하나만_인정한다():
    # 경남은행 오면우대처럼 신규고객 경로와 기존고객 경로 중 하나만 해당
    s = saving(
        [
            c(T.FIRST_CUSTOMER, 3.0, alternative_path="new"),  # 판단 불가 → 신규 경로 2.1
            c(T.CARD_USAGE, 2.0, required_amount=100_000, alternative_path="new"),
            c(T.MARKETING_CONSENT, 0.1, alternative_path="new"),
            c(T.SALARY_TRANSFER, 1.5, alternative_path="existing"),  # 기존 경로 3.6
            c(T.UTILITY_AUTO_DEBIT, 2.0, alternative_path="existing"),
            c(T.MARKETING_CONSENT, 0.1, alternative_path="existing"),
            c(T.NON_FACE_TO_FACE, 0.2),  # 공통
        ]
    )
    judged = conditions.evaluate(s, PROFILE, spending())

    # 어느 경로인지 모르므로 보수적으로 작은 경로(신규 2.1)를 쓴다
    assert conditions.achievable_bonus(s, judged) == pytest.approx(0.2 + 2.1)
    assert conditions.achievable_bonus(s, judged, best_path=True) == pytest.approx(0.2 + 3.6)
    assert conditions.max_possible_bonus(s) == pytest.approx(0.2 + 5.1)


def test_충족_가능한_조건이_없는_경로가_있으면_경로_우대는_0():
    s = saving(
        [
            c(T.FIRST_CUSTOMER, 3.0, alternative_path="new"),  # 판단 불가
            c(T.SALARY_TRANSFER, 1.5, alternative_path="existing"),
            c(T.MARKETING_CONSENT, 0.1),
        ]
    )

    assert conditions.achievable_bonus(s, conditions.evaluate(s, PROFILE, spending())) == 0.1


@pytest.mark.parametrize(
    ("condition", "switch"),
    [
        (c(T.SALARY_TRANSFER), True),  # 급여 계좌를 옮겨야 함
        (c(T.CARD_USAGE, required_amount=300_000), True),
        (c(T.UTILITY_AUTO_DEBIT, required_count=2), True),
        (c(T.MARKETING_CONSENT), False),  # 가입할 때 바로
        (c(T.DEPOSIT_KEEPING), False),
    ],
)
def test_계좌_카드를_옮겨야_하는_조건은_따로_표시한다(condition, switch):
    judged = conditions.evaluate(
        SavingConditions(fin_co_no="1", product_code="P", conditions=[condition]),
        PROFILE,
        spending(),
    )

    assert judged[0].achievable is True
    assert judged[0].requires_switch is switch
