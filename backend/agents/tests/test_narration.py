import pytest

from agents.narration import NarrationError, check_template, percent, render, times, won


@pytest.mark.parametrize(
    ("amount", "expected"),
    [
        (335_000, "33만 5,000원"),
        (2_300_000, "230만 원"),
        (14_900, "1만 4,900원"),
        (900, "900원"),
        (12_345_678, "1,234만 5,678원"),
        (-50_000, "-5만 원"),
    ],
)
def test_won_은_만_단위로_읽기_쉽게_쓴다(amount, expected):
    assert won(amount) == expected


def test_횟수와_금리_표기():
    assert times(13.7) == "14회"
    assert percent(4.7) == "연 4.7%"


def test_자리표시자에_값을_채운다():
    assert render("매달 {saving} 아껴요", {"saving": "3만 원"}) == "매달 3만 원 아껴요"


@pytest.mark.parametrize(
    "text",
    [
        "매달 30000원을 아껴요",  # 숫자 직접 사용
        "밤 9시 이후 배달",  # 시간도 숫자 금지
        "12개월이면 {saving}",  # 개월 수도 계산값이라 자리표시자
        "1년에 2번 {saving}",  # 기간 단위 말고 다른 숫자는 그대로 금지
        "11년이면 {saving}",
        "{unknown} 아껴요",  # 모르는 자리표시자
        "{saving 아껴요",  # 중괄호 짝
    ],
)
def test_규칙을_어긴_문장은_거부한다(text):
    with pytest.raises(NarrationError):
        check_template(text, {"saving"})


@pytest.mark.parametrize(
    "text",
    [
        # 오늘 새벽 정기 갱신 로그에서 거부되던 문장 (Gemini 문장이 템플릿으로 대체됨)
        "야식 주문을 줄이면 매달 {saving}을 아낄 수 있고 1년이면 {yearly_saving}이 됩니다.",
        "1주일에 한 번만 배달을 시켜 보세요.",
        "한 해 동안 모으면 {yearly_saving}이에요.",
    ],
)
def test_기간_단위_1년_1주일은_숫자를_써도_된다(text):
    check_template(text, {"saving", "yearly_saving"})


def test_필수_자리표시자가_없으면_거부한다():
    with pytest.raises(NarrationError, match="maturity"):
        check_template("{deposit}씩 넣어요", {"deposit", "maturity"}, required={"maturity"})


@pytest.mark.parametrize(
    ("template", "value", "expected"),
    [
        ("{x}를 받아요", "366만 2,578원", "366만 2,578원을 받아요"),
        ("{x}을 받아요", "연 4.7%", "연 4.7%를 받아요"),
        ("{x}가 넘어요", "14회", "14회가 넘어요"),
        ("{x}이 넘어요", "14회", "14회가 넘어요"),
        ("{x}는 좋아요", "케이뱅크", "케이뱅크는 좋아요"),
        ("{x}은 좋아요", "케이뱅크", "케이뱅크는 좋아요"),
        ("{x}로 넣고", "12개월", "12개월로 넣고"),
        ("{x}로 넣고", "3만 원", "3만 원으로 넣고"),
        ("{x}와 이자", "원금 30만 원", "원금 30만 원과 이자"),
    ],
)
def test_자리표시자_뒤_조사를_값에_맞춘다(template, value, expected):
    assert render(template, {"x": value}) == expected


def test_값의_첫_단어가_문장에_한_번_더_있으면_지운다():
    values = {"period": "최근 3개월", "saving": "8만 7,000원"}

    assert render("최근 {period} 동안 {saving}을 아꼈어요", values) == (
        "최근 3개월 동안 8만 7,000원을 아꼈어요"
    )
    assert render("{period} 동안", values) == "최근 3개월 동안"


def test_횟수_값_뒤에_번을_붙여도_한_번만_센다():
    assert render("결제 횟수는 {count}번입니다.", {"count": "2회"}) == "결제 횟수는 2회입니다."
    assert render("{count} 번 주문", {"count": "11회"}) == "11회 주문"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("만기 {maturity}을(를) 받아요", "만기 368만 2,490원을 받아요"),
        ("{bank}이(가) 좋아요", "카카오뱅크가 좋아요"),
        ("{bank}(으)로 옮기면", "카카오뱅크로 옮기면"),
    ],
)
def test_조사를_둘_다_쓰면_값에_맞는_하나로(text, expected):
    values = {"maturity": "368만 2,490원", "bank": "카카오뱅크"}
    assert render(text, values) == expected


def test_값의_끝_단어를_문장이_다시_쓰면_한_번만():
    values = {"benefit": "청년월세 한시 특별지원", "amount": "20만 원"}
    assert (
        render("{benefit} 특별지원 자격 확인하기", values) == "청년월세 한시 특별지원 자격 확인하기"
    )
    # 숫자가 들어간 끝 단어(금액)는 건드리지 않는다
    assert render("{amount} 원 단위", values) == "20만 원 원 단위"


@pytest.mark.parametrize(
    ("template", "value", "expected"),
    [
        ("{v}이나 반복", "14회", "14회나 반복"),
        ("{v}나 반복", "7만 원", "7만 원이나 반복"),
        ("{v}이라 좋아요", "10개월", "10개월이라 좋아요"),
        ("{v}라 좋아요", "600만 원", "600만 원이라 좋아요"),
        ("총 {v}예요", "10개월", "총 10개월이에요"),
        ("총 {v}이에요", "3회", "총 3회예요"),
    ],
)
def test_이나_이라_이에요도_값에_맞춘다(template, value, expected):
    assert render(template, {"v": value}) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("TOP 삼의 지출을 줄이면", "TOP 3의 지출을 줄이면"),
        ("TOP 삼를 줄이면", "TOP 3을 줄이면"),
        ("새는 돈 TOP 삼", "새는 돈 TOP 3"),
        ("새는 돈 세 가지", "새는 돈 세 가지"),
    ],
)
def test_TOP_삼은_숫자로_되돌린다(text, expected):
    assert render(text, {}) == expected


@pytest.mark.parametrize(
    ("template", "expected"),
    [
        ("{goal}를 이루려면", "첫 적금 시작 (월 30만 원)을 이루려면"),
        ("{goal}가 목표예요", "첫 적금 시작 (월 30만 원)이 목표예요"),
        ("{goal}와 함께", "첫 적금 시작 (월 30만 원)과 함께"),
    ],
)
def test_괄호로_끝나는_값은_괄호_안_마지막_글자로_조사를_맞춘다(template, expected):
    assert render(template, {"goal": "첫 적금 시작 (월 30만 원)"}) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("최근 삼개월 동안", "최근 3개월 동안"),
        ("최근 삼 개월", "최근 3개월"),
        ("(십이 개월)", "(12개월)"),
        ("이십사개월 뒤", "24개월 뒤"),
        ("일 년 뒤", "1년 뒤"),
        ("삼성 카드", "삼성 카드"),  # 기간이 아니면 그대로
        ("세 가지", "세 가지"),  # 고유어 수는 그대로
    ],
)
def test_한글로_풀어_쓴_기간은_아라비아_숫자로(text, expected):
    assert render(text, {}) == expected


@pytest.mark.parametrize(
    ("template", "expected"),
    [
        ("{bank}에서 {product} 가입하기", "카카오뱅크 AI 목표적금 가입하기"),
        ("카카오뱅크에서 {product} 가입하기", "카카오뱅크 AI 목표적금 가입하기"),
        ("{bank}의 {product}", "카카오뱅크 AI 목표적금"),
        (
            "{bank}에서 {other} 가입하기",
            "카카오뱅크에서 MZ 플랜적금 가입하기",
        ),  # 겹치지 않으면 그대로
    ],
)
def test_은행_이름_뒤에_같은_이름으로_시작하는_상품이_오면_한_번만(template, expected):
    values = {"bank": "카카오뱅크", "product": "카카오뱅크 AI 목표적금", "other": "MZ 플랜적금"}
    assert render(template, values) == expected
