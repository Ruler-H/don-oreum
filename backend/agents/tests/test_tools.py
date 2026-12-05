"""도구 함수 테스트. BigQuery 는 mock 하고, 규칙·계산 로직은 순수 함수로 검증한다."""

from datetime import date, datetime
from unittest.mock import patch

import pytest

from agents import tools
from agents.calculator import after_tax, interest_tax, savings_interest
from agents.schemas import LeakType, PolicyDoc

PERIOD = {"start_date": date(2026, 9, 1), "end_date": date(2026, 11, 30)}


# ---------------------------------------------------------------------------
# get_user_profile
# ---------------------------------------------------------------------------

PROFILE_ROW = {
    "user_id": "u001",
    "nickname": "하늘",
    "age": 26,
    "region": "제주시 노형동",
    "job": "IT 스타트업 신입 개발자",
    "employment_type": "정규직",
    "monthly_net_income": 2_300_000,
    "pay_day": 25,
    "housing_type": "원룸 월세",
    "monthly_rent": 450_000,
    "has_car": True,
}


def test_get_user_profile_는_프로필_계약으로_반환한다():
    with patch.object(tools, "query", return_value=[PROFILE_ROW]) as query:
        profile = tools.get_user_profile("u001")

    assert profile.nickname == "하늘"
    sql, params = query.call_args.args
    assert params == {"user_id": "u001"}
    assert "test-project.don_oreum.synthetic_users" in sql
    assert "SELECT *" not in sql


def test_없는_사용자는_LookupError():
    with patch.object(tools, "query", return_value=[]), pytest.raises(LookupError):
        tools.get_user_profile("nobody")


# ---------------------------------------------------------------------------
# get_monthly_spending
# ---------------------------------------------------------------------------

SPENDING_ROWS = [
    {**PERIOD, "direction": "입금", "category": "소득", "total": 6_900_000},
    {**PERIOD, "direction": "출금", "category": "주거", "total": -1_350_000},
    {**PERIOD, "direction": "출금", "category": "식비", "total": -1_629_500},
    {**PERIOD, "direction": "출금", "category": "구독", "total": -152_070},
]


def test_월평균_수입_지출과_카테고리를_계산한다():
    summary = tools.summarize_spending("u001", SPENDING_ROWS, months=3)

    assert summary.monthly_income == 2_300_000
    assert [c.category for c in summary.categories] == ["식비", "주거", "구독"]
    assert [c.monthly_amount for c in summary.categories] == [543_167, 450_000, 50_690]
    assert summary.monthly_spending == 543_167 + 450_000 + 50_690
    assert summary.savings_capacity == summary.monthly_income - summary.monthly_spending
    assert summary.period_start == date(2026, 9, 1)
    assert sum(c.share for c in summary.categories) == pytest.approx(1, abs=1e-3)


def test_get_monthly_spending_은_기간과_사용자를_파라미터로_넘긴다():
    with patch.object(tools, "query", return_value=SPENDING_ROWS) as query:
        tools.get_monthly_spending("u001", months=3)

    sql, params = query.call_args.args
    assert params == {"user_id": "u001", "months": 3}
    assert "test-project.don_oreum.synthetic_transactions" in sql
    assert "u001" not in sql  # 값은 SQL 에 직접 넣지 않는다


def test_거래가_없으면_LookupError():
    with patch.object(tools, "query", return_value=[]), pytest.raises(LookupError):
        tools.get_monthly_spending("nobody")


@pytest.mark.parametrize("months", [0, 13])
def test_분석_개월_수는_1에서_12_사이(months):
    with patch.object(tools, "query") as query, pytest.raises(ValueError):
        tools.get_monthly_spending("u001", months=months)
    query.assert_not_called()


# ---------------------------------------------------------------------------
# find_leaks
# ---------------------------------------------------------------------------

_seq = iter(range(1, 10_000))


def tx(category, subcategory, amount, hour=12, merchant="가맹점", recurring=False, month=9):
    """출금 거래 한 건 (amount 는 양수로 주면 음수로 바꾼다)."""
    n = next(_seq)
    return {
        "tx_id": f"u001-{n:04d}",
        "tx_at": datetime(2026, month, 1 + n % 27, hour, 0),
        "amount": -amount,
        "merchant": merchant,
        "category": category,
        "subcategory": subcategory,
        "is_recurring": recurring,
    }


def monthly(n, *args, **kwargs):
    """3개월 동안 매달 n건."""
    return [tx(*args, month=m, **kwargs) for m in (9, 10, 11) for _ in range(n)]


def leak_types(leaks):
    return {(leak.leak_type, leak.subcategory) for leak in leaks}


def test_구독은_전체를_한_항목으로_보고_겹치는_분류는_가장_비싼_하나만_남긴다():
    rows = [
        *monthly(1, "구독", "OTT", 17_000, merchant="넷플릭스", recurring=True),
        *monthly(1, "구독", "OTT", 14_900, merchant="유튜브 프리미엄", recurring=True),
        *monthly(1, "구독", "음악", 10_900, merchant="음원", recurring=True),
        *monthly(1, "구독", "멤버십", 7_890, merchant="쿠팡 와우", recurring=True),
    ]

    [leak] = tools.detect_leaks(rows, months=3)

    assert leak.leak_type == LeakType.SUBSCRIPTION
    assert leak.title == "구독 4개"
    assert leak.subcategory == "OTT"
    assert leak.monthly_amount == 50_690  # 구독 전체
    assert leak.reducible_amount == 14_900  # 겹치는 OTT 중 싼 쪽
    assert "넷플릭스, 유튜브 프리미엄, 음원, 쿠팡 와우" in leak.reason
    assert "OTT 서비스 2개가 겹칩니다" in leak.reason
    assert leak.tip


def test_겹치지_않아도_구독이_3개_이상이면_가장_싼_하나를_줄일_금액으로():
    rows = [
        *monthly(1, "구독", "OTT", 17_000, merchant="넷플릭스", recurring=True),
        *monthly(1, "구독", "음악", 10_900, merchant="음원", recurring=True),
        *monthly(1, "구독", "멤버십", 7_890, merchant="쿠팡 와우", recurring=True),
    ]

    [leak] = tools.detect_leaks(rows, months=3)

    assert (leak.title, leak.reducible_amount, leak.subcategory) == ("구독 3개", 7_890, None)


def test_구독이_둘이고_겹치지_않으면_후보가_아니다():
    rows = [
        *monthly(1, "구독", "OTT", 17_000, merchant="넷플릭스", recurring=True),
        *monthly(1, "구독", "음악", 10_900, merchant="음원", recurring=True),
    ]

    assert tools.detect_leaks(rows, months=3) == []


def test_육지_왕복_항공권은_제주만의_패턴으로_잡는다():
    rows = monthly(1, "교통", "항공권", 141_200, merchant="항공권 제주-김포 왕복")

    [leak] = tools.detect_leaks(rows, months=3)

    assert leak.leak_type == LeakType.TRANSPORT
    assert leak.title == "육지 왕복 항공권"
    assert leak.monthly_amount == 141_200
    assert leak.reducible_amount == 14_000  # 10% 를 천 원 단위로 내림
    assert "도민 할인" in leak.tip


def test_새는_돈_이름은_화면에_보일_말로():
    rows = [
        *monthly(4, "식비", "배달", 20_000, hour=22),
        *monthly(2, "쇼핑", "온라인", 50_000, hour=23),
        *monthly(9, "카페", "커피", 5_000),
        *monthly(9, "식비", "편의점", 3_000),
    ]

    titles = {leak.title for leak in tools.detect_leaks(rows, months=3)}

    assert titles == {
        "심야 배달",
        "심야 온라인 쇼핑",
        "잦은 카페 소액 결제",
        "잦은 편의점 소액 결제",
    }


def test_심야_배달과_쇼핑만_잡고_낮_거래는_제외한다():
    rows = [
        *monthly(4, "식비", "배달", 20_000, hour=22),
        *monthly(1, "식비", "배달", 20_000, hour=1),  # 새벽 1시도 심야
        *monthly(5, "식비", "배달", 20_000, hour=12),  # 점심 배달은 제외
        *monthly(2, "쇼핑", "온라인", 50_000, hour=23),
    ]

    leaks = {leak.leak_type: leak for leak in tools.detect_leaks(rows, months=3)}

    assert leaks[LeakType.DELIVERY].monthly_count == 5
    assert leaks[LeakType.DELIVERY].monthly_amount == 100_000
    assert leaks[LeakType.DELIVERY].reducible_amount == 50_000
    assert leaks[LeakType.LATE_NIGHT].monthly_amount == 100_000


def test_심야_거래가_월_2회_미만이면_후보가_아니다():
    rows = monthly(1, "식비", "배달", 20_000, hour=22)

    assert tools.detect_leaks(rows, months=3) == []


def test_잦은_소액_결제는_월_8회_이상이고_필수_지출은_제외한다():
    rows = [
        *monthly(9, "카페", "커피", 5_000),
        *monthly(7, "식비", "편의점", 3_000),  # 월 7회 → 기준 미달
        *monthly(22, "교통", "대중교통", 1_250),  # 버스비는 새는 돈이 아님
        *monthly(9, "식비", "외식", 12_000),  # 1만 원 초과
    ]

    leaks = tools.detect_leaks(rows, months=3)

    assert leak_types(leaks) == {(LeakType.SMALL_FREQUENT, "커피")}
    assert leaks[0].monthly_amount == 45_000
    assert leaks[0].reducible_amount == 13_000  # 30% 를 천 원 단위로 내림


def test_한_거래는_한_항목에만_들어간다():
    # 심야 편의점 소액 결제가 배달로 잡히면 소액 항목에서는 빠져야 한다
    rows = monthly(9, "식비", "배달", 9_000, hour=23)

    leaks = tools.detect_leaks(rows, months=3)

    assert leak_types(leaks) == {(LeakType.DELIVERY, "배달")}


def test_새는_돈은_줄일_수_있는_금액이_큰_순이고_근거는_최대_20건():
    rows = [*monthly(14, "식비", "배달", 25_000, hour=22), *monthly(9, "카페", "커피", 5_000)]

    leaks = tools.detect_leaks(rows, months=3)

    assert [leak.leak_type for leak in leaks] == [LeakType.DELIVERY, LeakType.SMALL_FREQUENT]
    assert len(leaks[0].evidence_tx_ids) == tools.MAX_EVIDENCE


def test_find_leaks_는_출금만_조회한다():
    with patch.object(tools, "query", return_value=[]) as query:
        assert tools.find_leaks("u001") == []

    sql, params = query.call_args.args
    assert "direction = '출금'" in sql
    assert params == {"user_id": "u001", "months": 3}


# ---------------------------------------------------------------------------
# search_savings
# ---------------------------------------------------------------------------


def option(code, max_rate, join_member="실명의 개인", max_limit=1_000_000, rate_type="단리"):
    return {
        "fin_co_no": "0010001",
        "product_code": code,
        "bank_name": "은행",
        "product_name": f"상품\n{code}",
        "join_member": join_member,
        "special_condition": "급여이체 시 우대",
        "max_limit": max_limit,
        "save_term_months": 12,
        "rate_type": rate_type,
        "reserve_type": "자유적립식",
        "base_rate": 3.0,
        "max_rate": max_rate,
    }


def test_월_한도를_넘거나_나이_조건이_안_맞는_상품은_뺀다():
    rows = [
        option("KIDS", 7.0, join_member="만 17세 미만의 실명의 개인"),
        option("SMALL", 6.0, max_limit=300_000),
        option("YOUTH", 5.5, join_member="만19세~만34세 개인"),
        option("ANY", 5.0, join_member=None, max_limit=None),
    ]

    offers = tools.filter_savings(rows, monthly_amount=500_000, age=26, limit=10)

    assert [o.product_code for o in offers] == ["YOUTH", "ANY"]
    assert offers[0].product_name == "상품 YOUTH"


def test_나이를_모르면_나이_조건으로_거르지_않는다():
    rows = [option("KIDS", 7.0, join_member="만 17세 미만")]

    assert len(tools.filter_savings(rows, 100_000, age=None, limit=10)) == 1


def test_기본_금리와_최고_금리로_만기_세후_이자를_계산한다():
    [offer] = tools.filter_savings([option("A", 7.0)], 500_000, age=26, limit=10)

    assert offer.after_tax_interest_at_base == after_tax(savings_interest(500_000, 12, 3.0, "단리"))
    assert offer.after_tax_interest_at_max == 192_470


def test_limit_개수까지만_반환한다():
    rows = [option(str(i), 5.0) for i in range(5)]

    assert len(tools.filter_savings(rows, 100_000, age=None, limit=2)) == 2


def test_search_savings_는_기간별_적금_조회를_재사용한다():
    with patch.object(tools, "list_savings_by_term", return_value=[option("A", 5.0)]) as list_:
        offers = tools.search_savings(12, 300_000, age=26)

    list_.assert_called_once_with(12)
    assert offers[0].monthly_deposit == 300_000


def test_월_납입액은_0보다_커야_한다():
    with pytest.raises(ValueError):
        tools.search_savings(12, 0)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("만 17세 미만의 실명의 개인", (0, 16)),
        ("우리아이통장을 보유한 만 0세 이상 만 17세 미만의 실명의 내국인", (0, 16)),
        ("만19세~만34세 개인 및 개인사업자", (19, 34)),
        ("· 토스뱅크 아이 통장을 보유한 15세 이하 실명의 개인", (0, 15)),
        ("만 14세이상 실명의 개인고객(1인 1계좌)", (14, 200)),
        ("실명의 개인 및 개인사업자", None),
        (None, None),
    ],
)
def test_가입_대상_문구에서_나이_범위를_뽑는다(text, expected):
    assert tools.parse_age_range(text) == expected


# ---------------------------------------------------------------------------
# calculator
# ---------------------------------------------------------------------------


def test_단리_적금_이자():
    # 50만 원 × 12개월 × 7%: 500,000 × 0.07 × 78 / 12 = 227,500
    assert savings_interest(500_000, 12, 7.0, "단리") == 227_500


def test_월복리는_단리보다_이자가_조금_많다():
    simple = savings_interest(500_000, 12, 6.25, "단리")
    compound = savings_interest(500_000, 12, 6.25, "복리")

    assert simple < compound < simple * 1.05


def test_세후_이자는_소득세_14퍼센트와_지방소득세를_세목별_10원_미만_버림으로_뗀다():
    # 227,500 × 14% = 31,850 / 지방소득세 31,850 × 10% = 3,185 → 3,180
    assert interest_tax(227_500) == 31_850 + 3_180
    assert after_tax(227_500) == 192_470
    # 10원 미만이 생기는 경우: 12,345 × 14% = 1,728.3 → 1,720 / 172 → 170
    assert interest_tax(12_345) == 1_720 + 170
    assert after_tax(0) == 0


@pytest.mark.parametrize("interest", [1, 99, 1_000, 123_456, 9_999_999])
def test_세금은_15_4퍼센트를_넘지_않고_20원_넘게_모자라지_않는다(interest):
    tax = interest_tax(interest)
    assert interest * 0.154 - 20 < tax <= interest * 0.154


def test_월복리는_매달_넣은_돈마다_남은_개월만큼_복리로_붙는다():
    # 10만 원 × 12개월 × 연 3% 월복리: Σ 100,000 × ((1 + 0.0025)^k − 1), k = 1…12 = 19,679.87…
    assert savings_interest(100_000, 12, 3.0, "복리") == 19_679
    # 같은 조건 단리: 100,000 × 0.03 × 78 / 12 = 19,500
    assert savings_interest(100_000, 12, 3.0, "단리") == 19_500


def test_금리_유형을_모르면_이자가_적은_단리로_계산한다():
    assert savings_interest(100_000, 12, 3.0, None) == savings_interest(100_000, 12, 3.0, "단리")


@pytest.mark.parametrize(
    ("monthly", "months", "rate"), [(0, 12, 5.0), (100_000, 0, 5.0), (100_000, 12, 0)]
)
def test_입력이_0이면_이자도_0(monthly, months, rate):
    assert savings_interest(monthly, months, rate, "단리") == 0


def test_get_savings_goal_은_저축_목표를_계약으로_반환한다():
    row = {"description": "1년 안에 비상금 1,000만 원", "target_amount": 10_000_000, "months": 12}
    with patch.object(tools, "query", return_value=[row]) as query:
        goal = tools.get_savings_goal("u001")

    assert (goal.target_amount, goal.months) == (10_000_000, 12)
    assert query.call_args.args[1] == {"user_id": "u001"}
    with patch.object(tools, "query", return_value=[]), pytest.raises(LookupError):
        tools.get_savings_goal("nobody")


def test_카드_사용액과_자동이체_건수를_계산한다():
    rows = [
        {
            **PERIOD,
            "direction": "입금",
            "category": "소득",
            "payment_method": "계좌이체",
            "total": 6_900_000,
            "recurring_merchants": 1,
        },
        {
            **PERIOD,
            "direction": "출금",
            "category": "식비",
            "payment_method": "신용카드",
            "total": -600_000,
            "recurring_merchants": 0,
        },
        {
            **PERIOD,
            "direction": "출금",
            "category": "식비",
            "payment_method": "체크카드",
            "total": -300_000,
            "recurring_merchants": 0,
        },
        {
            **PERIOD,
            "direction": "출금",
            "category": "통신",
            "payment_method": "자동이체",
            "total": -225_000,
            "recurring_merchants": 1,
        },
        {
            **PERIOD,
            "direction": "출금",
            "category": "차량",
            "payment_method": "자동이체",
            "total": -267_000,
            "recurring_merchants": 1,
        },
    ]

    summary = tools.summarize_spending("u001", rows, months=3)

    assert summary.monthly_card_spending == 300_000
    assert summary.auto_debit_count == 2
    assert {c.category for c in summary.categories} == {"식비", "통신", "차량"}


def test_get_saving_conditions_는_상품_키로_구조화_조건을_돌려준다():
    row = {
        "fin_co_no": "0010001",
        "product_code": "A",
        "monthly_min": 10_000,
        "monthly_max": 500_000,
        "terms_months": [12, 24],
        "max_total_bonus": None,
        "conditions": [
            {
                "condition_type": "salary_transfer",
                "description": "급여이체",
                "rate_bonus": 1.0,
                "required_amount": 500_000,
                "required_count": None,
                "min_age": None,
                "max_age": None,
                "exclusive_group": None,
            }
        ],
    }
    with patch.object(tools, "query", return_value=[row]) as query:
        result = tools.get_saving_conditions(["A", "A"])

    assert result[("0010001", "A")].conditions[0].rate_bonus == 1.0
    assert query.call_args.args[1] == {"codes": ["A"]}


def test_우대_조건_테이블이_없으면_빈_결과():
    from google.api_core.exceptions import NotFound

    with patch.object(tools, "query", side_effect=NotFound("no table")):
        assert tools.get_saving_conditions(["A"]) == {}
    assert tools.get_saving_conditions([]) == {}


@pytest.mark.parametrize(
    ("note", "expected"),
    [
        (  # 카카오뱅크 AI 목표적금 (공시 max_limit 비어 있음)
            "1. 가입방법 : 스마트폰\n2. 가입금액 : 1천원 이상(원단위)\n"
            "3. 가입기간 : 3개월 이상 ~ 12개월 이하(월, 일단위 지정 가능)\n"
            "4. 월 적립한도 : 1천원 이상 월 100만원 이하 원단위",
            1_000_000,
        ),
        ("월 납입한도 30만원 이내", 300_000),
        ("매월 1만원 이상 50만원 이하 자유적립", 500_000),
        ("가입금액: 1천원 이상 300만원 이하\n가입기간: 6개월 ~ 36개월", None),  # 월 한도 아님
        (None, None),
    ],
)
def test_공시_한도가_없으면_기타_안내에서_월_한도를_읽는다(note, expected):
    assert tools.monthly_limit_from_note(note) == expected


def test_기타_안내의_월_한도를_넘으면_뺀다():
    rows = [
        {**option("NOTE_SMALL", 6.0, max_limit=None), "etc_note": "월 적립한도 : 월 30만원 이하"},
        {**option("NOTE_BIG", 5.0, max_limit=None), "etc_note": "월 적립한도 : 월 100만원 이하"},
    ]

    [offer] = tools.filter_savings(rows, monthly_amount=590_000, age=26, limit=10)

    assert offer.product_code == "NOTE_BIG"
    assert offer.max_monthly_limit == 1_000_000


def test_get_policies_는_진행_중인_정책을_요청_순서대로_가져온다():
    row = {
        "policy_id": "",
        "name": "",
        "scope": "national",
        "category": "금융",
        "subcategory": "자산형성",
        "supervising_org": "금융위원회",
        "distance": 0.0,
    }
    rows = [{**row, "policy_id": "B", "name": "나"}, {**row, "policy_id": "A", "name": "가"}]
    with patch.object(tools, "query", return_value=rows) as query:
        docs = tools.get_policies(["A", "B"])

    sql, params = query.call_args.args
    assert "p.is_active" in sql
    assert params == {"policy_ids": ["A", "B"]}
    assert [d.policy_id for d in docs] == ["A", "B"]
    assert tools.get_policies([]) == []
    with pytest.raises(ValueError):
        tools.get_policies([str(i) for i in range(tools.MAX_POLICY_IDS + 1)])


def _policy(name, category, subcategory):
    return PolicyDoc(
        policy_id="p",
        name=name,
        scope="jeju",
        category=category,
        subcategory=subcategory,
        supervising_org="제주특별자치도",
        distance=0.1,
    )


@pytest.mark.parametrize(
    ("name", "category", "subcategory", "expected"),
    [
        ("청년미래적금", "금융･복지･문화", "취약계층 및 금융지원", True),
        ("청년 자산형성 지원(청년도약계좌)", "복지문화", "취약계층 및 금융지원", True),
        ("청년 전월세 대출보증", "주거", "전월세 및 주거급여 지원", True),
        ("제주 일자리 재형저축 사업", "일자리", "취업", True),  # 분야는 일자리지만 자산형성
        ("청년 공공일자리사업", "일자리", "취업", False),
        ("청년 희망이음 일자리(청년인턴)사업", "일자리", "취업", False),
        ("청년 체인지 메이커 아카데미 운영", "교육", "미래역량강화", False),
        ("청년 문화예술 패스", "금융･복지･문화", "문화활동 및 생활지원", False),
    ],
)
def test_정책은_금융_주거_자산형성_분야만_찾는다(name, category, subcategory, expected):
    assert tools.is_finance_policy(_policy(name, category, subcategory)) is expected


def test_search_policies_는_분야_조건을_SQL_에_넣는다():
    with (
        patch.object(tools, "embed", return_value=[[0.1, 0.2]]),
        patch.object(tools, "query", return_value=[]) as query,
    ):
        tools.search_policies("제주 청년 전세", 6)

    sql, params = query.call_args.args
    assert "@finance_category" in sql and "@finance_name" in sql
    assert params["finance_category"] == tools.FINANCE_CATEGORY
    assert params["finance_subcategory"] == tools.FINANCE_SUBCATEGORY
    assert params["search_k"] == 30 and params["top_k"] == 6


def test_적금마다_금감원_공시월을_넘긴다():
    [offer] = tools.filter_savings(
        [{**option("A", 7.0), "disclosure_month": "202611"}], 500_000, age=26, limit=10
    )
    [old] = tools.filter_savings([option("B", 7.0)], 500_000, age=26, limit=10)

    assert offer.disclosure_month == "202611"
    assert old.disclosure_month is None  # 예전 행·저장 결과에는 없다
