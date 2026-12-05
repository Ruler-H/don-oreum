"""정책 자격 조건 코드 판정 테스트 (구조화는 Gemini 를 mock 한다)."""

from unittest.mock import patch

import pytest

from agents import policy_rules
from agents.policy_rules import evaluate, lives_in_jeju, remaining_conditions
from agents.schemas import BenefitType, Eligibility, PolicyRequirements, UserProfile

HANEUL = UserProfile(
    user_id="u001",
    nickname="하늘",
    age=26,
    region="제주시 노형동",
    job="IT 스타트업 신입 개발자",
    employment_type="정규직",
    monthly_net_income=2_300_000,
    pay_day=25,
    housing_type="원룸 월세",
    monthly_rent=450_000,
    has_car=False,
    marital_status="미혼",
    household_size=1,
    company_size="중소기업",
    workplace_region="제주시",
)
EUNBYEOL = HANEUL.model_copy(
    update={
        "region": "서귀포시 동홍동",
        "housing_type": "행복주택",
        "monthly_net_income": 2_150_000,
        "workplace_region": "서귀포시",
    }
)
BADA = HANEUL.model_copy(
    update={
        "region": "제주시 아라동",
        "job": "공공기관 청년 인턴 (계약직)",
        "employment_type": "계약직",
        "housing_type": "본가 거주",
        "monthly_net_income": 1_800_000,
        "household_size": 4,
        "household_income": 6_500_000,
        "company_size": "공공기관",
    }
)


def req(**kw) -> PolicyRequirements:
    return PolicyRequirements(**{"benefit_type": BenefitType.HOUSING, **kw})


THIRTY_THOUSAND_HOUSE = req(
    marital="married_or_parent",
    homeless=True,
    public_rental="required",
    other_conditions=["도시근로자 월평균 소득 130% 이하", "공공임대주택 임대차 계약 완료"],
)
FUTURE_SAVINGS = req(
    benefit_type=BenefitType.ASSET_MATCHING,
    median_income_limit=200,
    personal_income_limit=75_000_000,
)
YOUTH_RENT = req(living_apart=True, homeless=True, median_income_limit=60)
LADDER = req(employment="regular", other_conditions=["제주 중소기업 재직"])


@pytest.mark.parametrize(
    ("profile", "ratio", "expected", "unmet"),
    [
        # 피드백: 은별·바다 모두 미혼이면 '3만원 주택'은 늘 해당 없음 (예전엔 실행마다 달라짐)
        (EUNBYEOL, 84, Eligibility.INELIGIBLE, ["신혼부부·기혼·자녀 양육 가구 대상 (현재 미혼)"]),
        (
            BADA,
            100,
            Eligibility.INELIGIBLE,
            [
                "신혼부부·기혼·자녀 양육 가구 대상 (현재 미혼)",
                "공공임대주택 입주자 대상 (현재 본가 거주)",
            ],
        ),
    ],
)
def test_3만원_주택은_미혼이면_늘_해당_없음(profile, ratio, expected, unmet):
    assert evaluate(THIRTY_THOUSAND_HOUSE, profile, ratio) == (expected, unmet)


@pytest.mark.parametrize(("profile", "ratio"), [(HANEUL, 90), (EUNBYEOL, 84), (BADA, 100)])
def test_청년미래적금은_세_명_모두_받을_수_있음(profile, ratio):
    assert evaluate(FUTURE_SAVINGS, profile, ratio) == (Eligibility.ELIGIBLE, [])


def test_청년월세는_본가_거주와_소득으로_해당_없음():
    eligibility, unmet = evaluate(YOUTH_RENT, BADA, 100)

    assert eligibility == Eligibility.INELIGIBLE
    assert unmet == [
        "부모와 따로 사는 청년 대상 (현재 본가 거주)",
        "가구 기준 중위소득 60% 이하 (현재 약 100%)",
    ]


def test_정규직_대상은_계약직이면_해당_없음_정규직이면_나머지_조건만_확인():
    assert evaluate(LADDER, BADA, 100) == (
        Eligibility.INELIGIBLE,
        ["정규직 대상 (현재 계약직)", "중소기업 재직자 대상 (현재 공공기관)"],
    )
    # 하늘은 제주 중소기업 정규직이라 회사 조건도 코드가 판정한다
    assert evaluate(LADDER, HANEUL, 90) == (Eligibility.ELIGIBLE, [])
    unknown = HANEUL.model_copy(update={"company_size": None, "workplace_region": None})
    assert evaluate(LADDER, unknown, 90) == (
        Eligibility.NEEDS_CHECK,
        ["제주 중소기업 재직 확인 필요"],
    )


# 일하는 청년 보금자리 지원 사업: 피드백 '고용보험 피보험자수 1인 이상 도내 중소기업 재직 확인 필요'
WORK_HOME = req(other_conditions=["고용보험 피보험자수 1인 이상 도내 중소기업 재직"])


@pytest.mark.parametrize(
    ("profile", "expected", "unmet"),
    [
        (HANEUL, Eligibility.ELIGIBLE, []),
        (EUNBYEOL, Eligibility.ELIGIBLE, []),
        (BADA, Eligibility.INELIGIBLE, ["중소기업 재직자 대상 (현재 공공기관)"]),
        (
            HANEUL.model_copy(update={"workplace_region": "제주 외 지역"}),
            Eligibility.INELIGIBLE,
            ["제주 소재 회사 재직자 대상 (현재 회사 제주 외 지역)"],
        ),
        (
            HANEUL.model_copy(update={"employment_type": "미취업", "company_size": None}),
            Eligibility.INELIGIBLE,
            ["회사에 다니는 청년 대상 (현재 미취업)"],
        ),
        (
            HANEUL.model_copy(update={"company_size": None}),
            Eligibility.NEEDS_CHECK,
            ["고용보험 피보험자수 1인 이상 도내 중소기업 재직 확인 필요"],
        ),
    ],
)
def test_도내_중소기업_재직_조건을_회사_규모와_소재지로_판정한다(profile, expected, unmet):
    assert evaluate(WORK_HOME, profile, 90) == (expected, unmet)


def test_재직_기간처럼_알_수_없는_내용이_있으면_충족으로_보지_않는다():
    six_months = req(other_conditions=["도내 중소기업 6개월 이상 재직"])

    assert evaluate(six_months, HANEUL, 90) == (
        Eligibility.NEEDS_CHECK,
        ["도내 중소기업 6개월 이상 재직 확인 필요"],
    )
    # 미충족은 그대로 판정한다
    assert evaluate(six_months, BADA, 100)[0] == Eligibility.INELIGIBLE


@pytest.mark.parametrize(
    ("public_rental", "profile", "ok"),
    [("required", EUNBYEOL, True), ("required", HANEUL, False), ("excluded", EUNBYEOL, False)],
)
def test_공공임대주택_대상_제외를_주거_형태로_판정한다(public_rental, profile, ok):
    eligibility, _ = evaluate(req(public_rental=public_rental), profile, 90)

    assert (eligibility == Eligibility.ELIGIBLE) is ok


@pytest.mark.parametrize(
    ("limit", "ratio", "expected"),
    [
        (60, 90, Eligibility.INELIGIBLE),  # 기준보다 10%p 넘게 높음
        (200, 100, Eligibility.ELIGIBLE),  # 10%p 넘게 낮음
        (100, 95, Eligibility.NEEDS_CHECK),  # 기준과 10%p 안
        (100, None, Eligibility.NEEDS_CHECK),  # 비율을 모름
    ],
)
def test_가구_중위소득은_비율과_10퍼센트포인트_여유로(limit, ratio, expected):
    eligibility, _ = evaluate(req(median_income_limit=limit), HANEUL, ratio)

    assert eligibility == expected


@pytest.mark.parametrize(
    ("limit", "expected"),
    [
        (75_000_000, Eligibility.ELIGIBLE),  # 실수령 2,760만 원 ÷ 0.8 도 한참 아래
        (30_000_000, Eligibility.NEEDS_CHECK),  # 실수령은 아래지만 세전이면 넘을 수 있음
        (20_000_000, Eligibility.INELIGIBLE),  # 실수령만으로도 넘음
    ],
)
def test_본인_연_소득_상한(limit, expected):
    eligibility, _ = evaluate(req(personal_income_limit=limit), HANEUL, 90)

    assert eligibility == expected


def test_고용_형태를_모르면_확인_필요():
    guest = HANEUL.model_copy(update={"employment_type": "입력 안 함"})

    assert evaluate(req(employment="employed"), guest, None) == (
        Eligibility.NEEDS_CHECK,
        ["재직 중인 청년 대상인지 확인 필요"],
    )


def test_지역_조건과_제주_정책():
    assert evaluate(req(region="서귀포시"), HANEUL, 90) == (
        Eligibility.INELIGIBLE,
        ["서귀포시 거주자 대상 (현재 제주시 노형동)"],
    )
    assert evaluate(req(region="서귀포시"), EUNBYEOL, 84)[0] == Eligibility.ELIGIBLE
    outside = HANEUL.model_copy(update={"region": "제주 외 지역"})
    assert evaluate(req(), outside, None, jeju_only=True)[0] == Eligibility.INELIGIBLE
    assert evaluate(req(), EUNBYEOL, 84, jeju_only=True)[0] == Eligibility.ELIGIBLE


@pytest.mark.parametrize(
    ("region", "jeju"),
    [("서귀포시 동홍동", True), ("제주시 아라동", True), ("제주 외 지역", False), ("서울", False)],
)
def test_제주_거주_판정(region, jeju):
    assert lives_in_jeju(region) is jeju


def test_구조화_필드와_겹치는_나머지_조건은_빼고_확인한다():
    r = req(
        living_apart=True,
        personal_income_limit=70_000_000,
        other_conditions=[
            "부모와 별도 거주하는 세대주",
            "본인 및 배우자 합산 연소득 7,000만원 이하",
            "재직 3개월 이상",
        ],
    )

    assert remaining_conditions(r) == ["재직 3개월 이상"]


def test_구조화는_정책_원문만_보내고_번호로_정책을_찾는다():
    from agents.schemas import PolicyDoc

    docs = [
        PolicyDoc(policy_id=f"p{i}", name=f"정책{i}", scope="jeju", distance=0.1) for i in range(8)
    ]
    batches = [
        policy_rules._Batch(
            policies=[
                policy_rules._Extracted(policy_no=n, benefit_type=BenefitType.CASH)
                for n in range(1, size + 1)
            ]
        )
        for size in (6, 2)
    ]
    with patch.object(policy_rules, "generate_json", side_effect=batches) as llm:
        found = policy_rules.extract(docs)

    assert llm.call_count == 2  # 6개씩
    assert set(found) == {f"p{i}" for i in range(8)}
    prompt = llm.call_args_list[0].args[0]
    assert "정책0" in prompt and "나이" in prompt and "혼인" not in prompt  # 사용자 정보 없음
    assert llm.call_args_list[0].kwargs["temperature"] == 0


def test_회사가_해_줘야_하는_조건은_재직_조건을_채워도_확인_필요():
    """일하는 청년 보금자리: 회사가 숙소를 주거나 주거지원비를 줘야 한다 (사용자 정보로 모름)."""
    housing = WORK_HOME.model_copy(
        update={"employer_conditions": ["회사가 숙소를 제공하거나 주거지원비를 지급"]}
    )

    assert evaluate(housing, EUNBYEOL, 90) == (
        Eligibility.NEEDS_CHECK,
        ["회사가 숙소를 제공하거나 주거지원비를 지급 확인 필요"],
    )
    # 재직 조건이 안 맞으면 그대로 해당 없음
    assert evaluate(housing, BADA, 90)[0] == Eligibility.INELIGIBLE


def test_회사_쪽_조건이라도_회사_규모_소재지로_알_수_있으면_판정한다():
    sme = req(employer_conditions=["고용보험 피보험자수 1인 이상 도내 중소기업"])
    small = req(employer_conditions=["5인 미만 중소기업"])

    assert evaluate(sme, EUNBYEOL, 90) == (Eligibility.ELIGIBLE, [])
    assert evaluate(sme, BADA, 90)[0] == Eligibility.INELIGIBLE  # 공공기관
    # 기존 조건과 회사 쪽 조건에 같은 조건이 겹쳐도 이유는 한 번만
    both = WORK_HOME.model_copy(update={"employer_conditions": ["도내 중소기업"]})
    assert evaluate(both, BADA, 90) == (
        Eligibility.INELIGIBLE,
        ["중소기업 재직자 대상 (현재 공공기관)"],
    )
    # 인원 상한은 회사 규모로 알 수 없다
    assert evaluate(small, EUNBYEOL, 90) == (
        Eligibility.NEEDS_CHECK,
        ["5인 미만 중소기업 확인 필요"],
    )
