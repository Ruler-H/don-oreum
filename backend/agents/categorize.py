"""가맹점 이름 → 지출 분류 (카테고리, 세부).

거래 내역 파일에는 분류가 없어 이름으로 나눈다.
1. 규칙: 자주 쓰는 가맹점·업종 낱말 (RULES, 위에서부터 먼저 맞는 것)
2. 규칙에 안 걸린 이름만 Gemini 가 정해진 목록(LABELS) 안에서 고른다 (금액·날짜는 보내지 않는다)
3. Gemini 가 실패하면 '기타'

분류 체계는 합성 데이터(data/synthetic_generate.py)와 같다. 새는 돈 규칙(tools.detect_leaks)과
탐나는전 대상(local_currency.ELIGIBLE_SUBCATEGORIES)이 이 이름을 그대로 쓴다.
"""

import logging
import re
from typing import Literal

from pydantic import Field

from agents.llm import LLMError, generate_json
from agents.schemas import Contract

logger = logging.getLogger(__name__)

OTHER = ("기타", "기타")
# 지출이 아닌 줄 (카드대금은 카드 내역과 겹치고, 저축·투자는 쓴 돈이 아니다)
CARD_BILL = ("카드대금", "카드대금")
SAVING = ("저축", "저축·투자")
NOT_SPENDING = frozenset({CARD_BILL[0], SAVING[0]})
# 소비가 아니라 빚을 갚거나 목돈이 옮겨 간 출금: 기본으로 지출에서 빼 두고 사용자가 넣을 수 있게
# (매달 내는 원리금은 고정 지출이라 넣는 게 맞을 수 있다. statement.read_files 의 set_aside)
# 계좌번호만 있거나 은행으로 보낸 이체: 내 다른 계좌·적금·카드값·대출일 수 있어 기본으로 빼 둔다
TRANSFER = ("계좌이체", "계좌이체")
CASH = ("현금", "현금 인출")  # ATM 에서 찾은 현금은 쓰는 돈으로 본다
LOAN = ("대출상환", "대출상환")
# 대출 이자는 원금과 달리 실제로 나가는 비용이라 지출에 넣는다 (적요 '대출이자')
LOAN_INTEREST = ("금융", "대출 이자")
# 사람 이름으로 보낸 이체 (월세·회비·더치페이·가족): 쓴 돈이지만 무엇에 썼는지는 모른다
PERSON = ("송금", "사람에게 보낸 돈")
DEPOSIT = ("보증금", "보증금·목돈")

# (낱말들, 카테고리, 세부). 위에서부터 먼저 맞는 것 (예: 쿠팡이츠 → 배달, 쿠팡 → 온라인 쇼핑)
RULES: list[tuple[tuple[str, ...], str, str]] = [
    (("카드대금", "카드결제", "카드값", "결제대금"), *CARD_BILL),
    (("대출이자",), *LOAN_INTEREST),
    (("대출", "상환", "원리금", "주담대", "학자금"), *LOAN),
    (("보증금", "계약금", "잔금", "중도금", "전세금"), *DEPOSIT),
    (("ATM", "현금인출", "CD출금"), *CASH),
    (("은행", "저축은행", "캐피탈", "새마을금고", "신협", "우체국"), *TRANSFER),
    (("탐나는전", "페이충전", "머니충전", "선불충전"), "충전", "선불·페이 충전"),
    (("적금", "예금", "저축", "증권", "투자", "청약", "ISA", "연금저축"), *SAVING),
    (("배달의민족", "배민", "요기요", "쿠팡이츠", "땡겨요", "배달"), "식비", "배달"),
    # 카페 브랜드는 구독(음악 '벅스' ⊂ '스타벅스')보다 먼저
    (
        ("스타벅스", "투썸", "이디야", "메가커피", "메가MGC", "메가엠지씨", "컴포즈", "빽다방")
        + ("할리스", "폴바셋", "블루보틀", "커피", "카페", "COFFEE", "CAFE"),
        "카페",
        "커피",
    ),
    (
        ("넷플릭스", "NETFLIX", "유튜브", "YOUTUBE", "티빙", "TVING", "웨이브", "WAVVE", "왓챠")
        + ("디즈니", "DISNEY", "쿠팡플레이", "라프텔"),
        "구독",
        "OTT",
    ),
    (
        ("멜론", "지니뮤직", "스포티파이", "SPOTIFY", "벅스", "FLO", "바이브", "음원"),
        "구독",
        "음악",
    ),
    (
        ("와우", "멤버십", "멤버스", "네이버플러스", "배민클럽", "스마일클럽", "유니버스클럽"),
        "구독",
        "멤버십",
    ),
    (
        ("ICLOUD", "APPLE.COM", "애플", "CHATGPT", "OPENAI", "구글원", "GOOGLEONE")
        + ("ANTHROPIC", "CLAUDE"),
        "구독",
        "앱",
    ),
    (
        ("대한항공", "아시아나", "제주항공", "진에어", "티웨이", "에어부산", "이스타", "에어서울")
        + ("항공",),
        "교통",
        "항공권",
    ),
    (
        ("KTX", "SRT", "코레일", "버스", "지하철", "티머니", "교통카드", "캐시비"),
        "교통",
        "대중교통",
    ),
    (("택시", "카카오T", "카카오모빌리티", "우티"), "교통", "택시"),
    (
        ("주유", "SK에너지", "GS칼텍스", "S-OIL", "에쓰오일", "현대오일뱅크", "오일", "충전소"),
        "교통",
        "유류비",
    ),
    (
        ("GS25", "지에스25", "CU", "씨유", "세븐일레븐", "코리아세븐", "이마트24", "미니스톱")
        + ("편의점",),
        "식비",
        "편의점",
    ),
    (
        ("이마트", "트레이더스", "노브랜드", "홈플러스", "롯데마트", "하나로마트", "코스트코")
        + ("식자재", "마트", "정육점", "채소", "과일"),
        "생활",
        "장보기",
    ),
    (
        ("쿠팡", "11번가", "G마켓", "지마켓", "옥션", "무신사", "에이블리", "지그재그", "29CM")
        + ("SSG", "오늘의집", "알리익스프레스", "테무", "TEMU", "컬리", "네이버페이", "카카오페이")
        + ("라이브커머스", "커머스", "쇼핑", "몰"),
        "쇼핑",
        "온라인",
    ),
    (
        ("SKT", "SK텔레콤", "KT", "LG유플러스", "U+", "유플러스", "알뜰폰", "통신")
        # 알뜰폰 회사 (은행 내역에는 회사 이름으로 찍힌다)
        + ("아이즈비전", "아이즈모바일", "헬로모바일", "리브모바일", "리브엠", "토스모바일")
        + ("프리텔레콤", "KT엠모바일", "SK세븐모바일", "세븐모바일"),
        "통신",
        "휴대폰",
    ),
    (("KCTV", "케이블TV", "SK브로드밴드", "LG헬로비전", "IPTV"), "통신", "인터넷·TV"),
    (("다이소",), "생활", "생활용품"),
    (
        ("트립닷컴", "TRIP.COM", "야놀자", "여기어때", "에어비앤비", "AIRBNB", "아고다", "AGODA")
        + ("부킹닷컴", "BOOKING", "호텔", "리조트", "펜션", "게스트하우스"),
        "여가",
        "여행·숙박",
    ),
    (
        ("세외수입", "지방세", "국세", "과태료", "범칙금", "위택스", "WETAX", "홈택스", "국세청")
        + ("특별자치도", "시청", "구청", "군청", "주민센터", "행정복지센터"),
        "세금",
        "세금·공과금",
    ),
    (("정비", "타이어", "세차", "카센터", "자동차검사"), "차량", "정비"),
    (("용돈", "생활비", "부모님"), "가족", "용돈"),
    (("월세", "임대료", "임대인"), "주거", "월세"),
    (("관리비", "전기", "한전", "가스", "수도", "도시가스"), "주거", "관리비"),
    (("보험", "화재", "생명"), "보험", "보험"),
    (("병원", "의원", "약국", "치과", "한의원", "의료"), "의료", "병원·약국"),
    (("미용", "헤어", "올리브영", "네일", "뷰티"), "생활", "미용"),
    (
        (
            "CGV",
            "메가박스",
            "롯데시네마",
            "영화",
            "노래",
            "PC방",
            "피시방",
            "볼링",
            "술집",
            "호프",
            "주점",
            "포차",
            "모임",
        ),
        "여가",
        "문화·여가",
    ),
    (
        ("학원", "교육", "인강", "클래스101", "서점", "교보문고", "예스24", "알라딘", "도서"),
        "교육",
        "자기계발",
    ),
    (
        ("식당", "국밥", "분식", "김밥", "치킨", "피자", "버거", "맥도날드", "롯데리아", "맘스터치")
        + ("고기", "횟집", "반점", "짜장", "냉면", "국수", "밥", "백반", "레스토랑", "파스타")
        + ("베이커리", "파리바게뜨", "뚜레쥬르", "제과", "소바", "우동", "라멘", "돈까스")
        + ("돈가스", "스시", "초밥", "카레", "샐러드", "떡볶이", "곱창", "족발", "보쌈", "순대")
        + ("해장", "갈비", "삼겹"),
        "식비",
        "외식",
    ),
]

# Gemini 가 고를 수 있는 분류 (규칙과 같은 체계, '카테고리/세부')
LABELS: tuple[str, ...] = tuple(dict.fromkeys(f"{cat}/{sub}" for _, cat, sub in RULES)) + (
    f"{OTHER[0]}/{OTHER[1]}",
)
MAX_AI_MERCHANTS = 150  # 한 번에 Gemini 로 분류할 가맹점 수 (넘는 것은 '기타')
AI_TIMEOUT_MS = 15_000

SYSTEM = """너는 카드·은행 거래 내역의 가맹점 이름을 지출 분류로 나누는 분류기다.
- 주어진 분류 목록 안에서만 고른다. 목록에 없는 분류를 만들지 않는다.
- 이름만 보고 알기 어려우면 '기타/기타'를 고른다. 추측으로 다른 분류에 넣지 않는다.
- 입력한 가맹점 이름을 바꾸지 말고 그대로 돌려준다."""


def _key(text: str) -> str:
    return re.sub(r"\s+", "", text).upper()


_RULE_KEYS = [(tuple(_key(w) for w in words), cat, sub) for words, cat, sub in RULES]


_ACCOUNT_NUMBER = re.compile(r"[\d\-\s]{8,}")
# 은행 적요(거래 종류)만 보고도 알 수 있는 것: 카드값·대출·저축은 상대방 이름과 상관없이
MEMO_KINDS = frozenset({CARD_BILL[0], SAVING[0], LOAN[0], DEPOSIT[0], CASH[0], LOAN_INTEREST[0]})
# 사람 이름: 한글 2~4자 (은행 내역은 '고영배(처량공'처럼 뒤가 잘리거나 괄호 설명이 붙는다)
_PERSON = re.compile(r"[가-힣]{2,4}")


def is_person(name: str) -> bool:
    """이체 상대방이 사람 이름으로 보이는지. 규칙에 맞는 가맹점·기관이 아닐 때만 쓴다."""
    head = name.split("(")[0].strip()
    return bool(_PERSON.fullmatch(head)) and by_rule(head) is None


def by_memo(memo: str) -> tuple[str, str] | None:
    """은행 적요로 정해지는 분류 (예: 적요 '카드결제' + 내용 '신한카드' → 카드대금)."""
    found = by_rule(memo) if memo else None
    return found if found and found[0] in MEMO_KINDS else None


def by_rule(merchant: str) -> tuple[str, str] | None:
    """규칙으로 나눈다. 맞는 규칙이 없으면 None."""
    if _ACCOUNT_NUMBER.fullmatch(merchant.strip()):
        return TRANSFER  # 상대방이 계좌번호뿐인 이체
    name = _key(merchant)
    for words, cat, sub in _RULE_KEYS:
        if any(_matches(word, name) for word in words):
            return cat, sub
    return None


def _matches(word: str, name: str) -> bool:
    # 'KT'·'CU' 같은 짧은 영문 낱말은 다른 단어 속(예: 'KTX', 'CUP')에서 맞지 않게 단어 경계로
    if len(word) <= 3 and word.isascii() and word.isalpha():
        return re.search(rf"(?<![A-Z]){re.escape(word)}(?![A-Z])", name) is not None
    return word in name


class MerchantLabel(Contract):
    merchant: str
    label: Literal[LABELS] = Field(description="분류 목록 중 하나 ('카테고리/세부')")  # type: ignore[valid-type]


class MerchantLabels(Contract):
    items: list[MerchantLabel]


def classify(
    merchants: list[str], *, use_llm: bool = True
) -> tuple[dict[str, tuple[str, str]], int]:
    """가맹점 → (카테고리, 세부). 두 번째 값은 Gemini 가 나눈 가맹점 수."""
    result: dict[str, tuple[str, str]] = {}
    unknown: list[str] = []
    for m in dict.fromkeys(merchants):
        if (found := by_rule(m)) is not None:
            result[m] = found
        else:
            unknown.append(m)
    ai = _by_llm(unknown[:MAX_AI_MERCHANTS]) if use_llm and unknown else {}
    for m in unknown:
        result[m] = ai.get(m, OTHER)
    return result, sum(1 for m in unknown if m in ai and ai[m] != OTHER)


def _by_llm(merchants: list[str]) -> dict[str, tuple[str, str]]:
    prompt = (
        "아래 가맹점 이름을 분류 목록 중 하나로 나눠라.\n"
        f"분류 목록: {', '.join(LABELS)}\n\n가맹점:\n" + "\n".join(f"- {m}" for m in merchants)
    )
    try:
        labels = generate_json(
            prompt, MerchantLabels, system=SYSTEM, light=True, timeout_ms=AI_TIMEOUT_MS
        )
    except LLMError as exc:
        logger.warning("가맹점 분류(Gemini) 실패 → 기타: %s", exc)
        return {}
    asked = set(merchants)
    out: dict[str, tuple[str, str]] = {}
    for item in labels.items:
        if item.merchant in asked:
            cat, sub = item.label.split("/", 1)
            out[item.merchant] = (cat, sub)
    return out
