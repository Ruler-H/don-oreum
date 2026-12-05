"""LLM 설명 문장에 숫자를 코드가 채워 넣는다.

LLM 은 숫자 대신 {saving} 같은 자리표시자만 쓴다. 숫자를 직접 쓰면 거부하고,
코드가 계산한 값만 자리표시자에 넣는다. 그래서 사용자에게 보이는 숫자는 모두 SQL·계산기 값이다.
"""

import re
from collections.abc import Mapping
from string import Formatter

_DIGIT = re.compile(r"\d")
# 계산값이 아닌 기간 단위 표현은 숫자를 써도 된다 ('1년이면 {yearly_saving}', '1주일에 한 번').
# 금액·개월 수·횟수처럼 계산값은 여전히 자리표시자만 쓴다
_UNIT_PERIOD = re.compile(r"(?<!\d)1\s*(?:년|주일|주)(?![\d만천백])")


class NarrationError(ValueError):
    """자리표시자 규칙을 어긴 문장."""


def check_template(text: str, allowed: set[str], required: set[str] = frozenset()) -> None:
    """숫자를 직접 쓰지 않았고, 허용된 자리표시자만 썼고, 필수 자리표시자를 모두 썼는지 확인한다."""
    try:
        fields = [name for _, name, _, _ in Formatter().parse(text) if name is not None]
    except ValueError as exc:
        raise NarrationError(f"중괄호가 짝이 맞지 않습니다: {text!r}") from exc
    if unknown := {f for f in fields if f not in allowed}:
        raise NarrationError(f"모르는 자리표시자 {sorted(unknown)}: {text!r}")
    if missing := required - set(fields):
        raise NarrationError(f"필수 자리표시자 {sorted(missing)} 가 없습니다: {text!r}")
    literal = "".join(part for part, *_ in Formatter().parse(text))
    if _DIGIT.search(_UNIT_PERIOD.sub("", literal)):
        raise NarrationError(f"숫자를 직접 썼습니다 (자리표시자를 써야 함): {text!r}")


def render(text: str, values: Mapping[str, str]) -> str:
    """자리표시자를 값으로 바꾸고, 바로 뒤 조사(을/를, 이/가 …)를 값의 끝 글자에 맞춘다."""
    check_template(text, set(values))
    # '{maturity}을(를)'처럼 조사를 둘 다 쓰면 앞의 것만 남겨 아래에서 값에 맞춘다
    text = _BOTH_PARTICLES.sub(r"}\1", text).replace("}(으)로", "}로")

    def replace(m: re.Match[str]) -> str:
        value = values[m[1]]
        return value + _particle(value, m[2]) if m[2] else value

    rendered = _PLACEHOLDER.sub(replace, text)
    # 값이 '최근 3개월'인데 문장이 '최근 {period}'면 '최근 최근 3개월'이 된다. 겹친 첫 단어를 지운다
    # 값이 '청년월세 한시 특별지원'인데 문장이 '{benefit} 특별지원'이면 끝 단어가 겹친다
    for value in values.values():
        first = value.split(" ", 1)[0]
        if first and " " in value:
            rendered = rendered.replace(f"{first} {value}", value)
            # '카카오뱅크에서 카카오뱅크 AI 목표적금': 은행 이름 + 조사 뒤에 그 이름으로 시작하는 값
            rendered = re.sub(
                rf"{re.escape(first)}(?:에서|의|은행에서)\s+(?={re.escape(value)})", "", rendered
            )
        last = value.rsplit(" ", 1)[-1]
        if len(last) >= 2 and not any(ch.isdigit() for ch in last):
            rendered = rendered.replace(f"{value} {last}", value)
    # 값이 '2회'인데 문장이 '{count}번'이면 '2회번'이 된다
    rendered = _COUNT_DOUBLED.sub(r"\1회", rendered)
    # 숫자를 못 쓰게 하면 'TOP 3'을 'TOP 삼'·'TOP 세'로 쓴다. 숫자로 되돌리고 조사를 맞춘다
    rendered = _TOP_THREE.sub(lambda m: "TOP 3" + _top_particle(m[1]), rendered)
    # 숫자를 못 쓰게 하면 기간을 '삼개월'·'십이 개월'처럼 한글로 풀어 쓴다. 아라비아 숫자로 되돌린다
    return _KOREAN_PERIOD.sub(lambda m: f"{_SINO[m[1]]}{m[2]}", rendered)


_BOTH_PARTICLES = re.compile(r"\}(을|를|이|가|은|는|과|와)\((?:을|를|이|가|은|는|과|와)\)")
_COUNT_DOUBLED = re.compile(r"(\d)회\s?번")
# 한자어 수 (기간에 쓰는 것만). 긴 것부터 맞춘다
_SINO = {
    "삼십육": 36,
    "이십사": 24,
    "십이": 12,
    "십일": 11,
    "십": 10,
    "일": 1,
    "이": 2,
    "삼": 3,
    "사": 4,
    "오": 5,
    "육": 6,
    "칠": 7,
    "팔": 8,
    "구": 9,
}
# 앞이 글자가 아닐 때만 ('최근 삼개월', '(십이 개월') — '이 개월'처럼 지시어로 읽힐 말은 거의 없다
_KOREAN_PERIOD = re.compile(r"(?<![가-힣])(" + "|".join(_SINO) + r")\s?(개월|년)")
_TOP_THREE = re.compile(r"TOP\s*(?:삼|셋)(을|를|이|가|은|는|과|와|으로|로|의)?(?![가-힣])")


_PLACEHOLDER = re.compile(
    r"\{(\w+)\}(으로|로|이에요|예요|이나|이라|을|를|이|가|은|는|과|와|나|라)?"
)
# (받침 있을 때, 받침 없을 때)
_PARTICLES = {
    "을": ("을", "를"),
    "를": ("을", "를"),
    "이": ("이", "가"),
    "가": ("이", "가"),
    "은": ("은", "는"),
    "는": ("은", "는"),
    "과": ("과", "와"),
    "와": ("과", "와"),
    "으로": ("으로", "로"),
    "로": ("으로", "로"),
    "이에요": ("이에요", "예요"),
    "예요": ("이에요", "예요"),
    "이나": ("이나", "나"),
    "나": ("이나", "나"),
    "이라": ("이라", "라"),
    "라": ("이라", "라"),
}
# 끝이 한글이 아닐 때 읽는 소리의 받침 여부 (%: 퍼센트)
_TRAILING_BATCHIM = {"%": False}


def _top_particle(particle: str | None) -> str:
    if not particle:
        return ""
    return particle if particle == "의" else _particle("3", particle)


def _particle(value: str, particle: str) -> str:
    with_batchim, without = _PARTICLES[particle]
    # '첫 적금 시작 (월 30만 원)'처럼 괄호·따옴표로 끝나면 그 안의 마지막 글자로 읽는다
    last = value.rstrip(" )]}\"'’”」』")[-1:] or " "
    if "가" <= last <= "힣":
        jong = (ord(last) - ord("가")) % 28
        if particle in ("으로", "로") and jong == 8:  # ㄹ 받침 뒤는 '로'
            return without
        return with_batchim if jong else without
    if last.isdigit():
        return with_batchim if last in "013678" else without  # 영 일 삼 육 칠 팔 → 받침
    return with_batchim if _TRAILING_BATCHIM.get(last, False) else without


def product_label(bank: str, product: str) -> str:
    """은행 이름을 두 번 쓰지 않는다.

    '카카오뱅크' + '카카오뱅크 AI 목표적금' → '카카오뱅크 AI 목표적금'
    """
    return product if product.startswith(bank) else f"{bank} {product}"


def won(amount: int) -> str:
    """원 단위 금액을 읽기 쉬운 한국어로. 335000 → '33만 5,000원', 2300000 → '230만 원'"""
    sign = "-" if amount < 0 else ""
    amount = abs(amount)
    man, rest = divmod(amount, 10_000)
    if man and rest:
        return f"{sign}{man:,}만 {rest:,}원"
    if man:
        return f"{sign}{man:,}만 원"
    return f"{sign}{rest:,}원"


def times(count: float) -> str:
    return f"{count:.0f}회"


def percent(rate: float) -> str:
    return f"연 {rate:g}%"
