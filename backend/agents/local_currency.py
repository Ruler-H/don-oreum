"""제주 지역화폐 '탐나는전' 절약 계산 (규칙, LLM 아님).

정책 (2026-12-01 기사로 확인):
- 연매출 10억 원 이하 소상공인 가맹점 결제액의 10% 를 포인트로 적립 (경향신문 2026-08-04)
- 2026년 12월 1일~연말: 월 결제 한도 100만 → 200만 원, 적립률 10% 유지, 최대 20만 원
  (제주의소리·뉴스1 2026-12-01)
- 12월 이전 한도는 기사마다 다르다: 경향신문(8월)은 월 70만 원, 12월 기사는 '100만 원에서'
  200만 원으로 늘었다고 쓴다. 시연(12월)에는 200만 원이 적용되고, 12월 이후 한도는 새 발표를
  확인해 POLICIES 를 고친다.
출처 링크는 SOURCES 로 결과에 실어 화면에 보여 준다.

거래 내역에는 가맹점 매출 규모가 없으므로 보수적으로 잡는다:
외식·카페·장보기만 대상으로 보고, 대형마트·하나로마트·프랜차이즈 매장
(연매출 10억 원 초과이거나 직영점일 가능성)과 배달앱·온라인 결제는 뺀다.
어떤 가맹점을 넣고 뺐는지 결과에 남겨 화면에 보여 준다.
정책이 바뀌면 POLICIES 만 고친다.
"""

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_DOWN, Decimal

NAME = "탐나는전"
ELIGIBLE_SUBCATEGORIES = ("외식", "커피", "장보기")
EXCLUDED_MERCHANT_WORDS = (
    "대형마트",
    "하나로마트",
    "프랜차이즈",
    # 직접 올린 거래 내역의 실제 가맹점 이름 (대형마트·프랜차이즈 브랜드)
    "이마트",
    "홈플러스",
    "롯데마트",
    "코스트코",
    "스타벅스",
    "투썸",
    "이디야",
    "메가커피",
    "메가MGC",
    "컴포즈",
    "빽다방",
    "할리스",
    "맥도날드",
    "버거킹",
    "롯데리아",
    "맘스터치",
    "파리바게뜨",
    "뚜레쥬르",
)
SOURCE = (
    "제주특별자치도 발표 (2026-12-01): 12월 월 결제 한도 100만→200만 원, 적립률 10% 유지. "
    "적립은 연매출 10억 원 이하 소상공인 가맹점 결제만"
)
# 화면 '근거' 링크 (기사 제목, 날짜, 주소)
SOURCES = [
    (
        "제주의소리 · 12월 한달간 제주 '탐나는전' 포인트 적립 2배 확대",
        "2026-12-01",
        "https://www.jejusori.net/news/articleView.html?idxno=508843",
    ),
    (
        "뉴스1 · 제주, 탐나는전 12월 적립 한도 2배 확대…최대 20만원 혜택",
        "2026-12-01",
        "https://www.news1.kr/local/jeju/6371631",
    ),
    (
        "경향신문 · 탐나는전 캐시백 재개 (연매출 10억 원 이하 소상공인 가맹점 10%)",
        "2026-08-04",
        "https://www.khan.co.kr/article/202608041602001",
    ),
]


@dataclass(frozen=True)
class Policy:
    start: date
    end: date | None  # None 이면 다음 정책까지
    reward_rate: Decimal
    monthly_payment_cap: int  # 월 적립 대상 결제 한도(원)
    note: str


POLICIES = [
    Policy(date(2026, 1, 1), None, Decimal("0.10"), 1_000_000, "월 결제 100만 원까지 10% 적립"),
    Policy(
        date(2026, 12, 1),
        date(2026, 12, 31),
        Decimal("0.10"),
        2_000_000,
        "12월 한 달 월 결제 200만 원까지 10% 적립 (한도 2배)",
    ),
]


def policy_on(day: date) -> Policy:
    """그날 적용되는 정책 (기간이 정해진 특별 정책이 우선)."""
    active = [p for p in POLICIES if p.start <= day and (p.end is None or day <= p.end)]
    if not active:
        raise LookupError(f"{day} 에 적용되는 탐나는전 정책이 없습니다")
    return max(active, key=lambda p: (p.end is not None, p.start))


def monthly_reward(eligible_monthly: int, policy: Policy) -> int:
    """월 적립액 = min(대상 결제액, 한도) × 적립률 (원 단위 버림)."""
    return reward(eligible_monthly, policy.reward_rate, policy.monthly_payment_cap)


def reward(eligible_monthly: int, rate: Decimal, cap: int) -> int:
    base = Decimal(min(max(eligible_monthly, 0), cap))
    return int((base * rate).quantize(Decimal(1), rounding=ROUND_DOWN))


def is_excluded(merchant: str) -> bool:
    """적립 대상에서 빼는 가맹점인지 (BigQuery 쿼리의 REGEXP_CONTAINS 와 같은 판정)."""
    return any(word in merchant for word in EXCLUDED_MERCHANT_WORDS)
