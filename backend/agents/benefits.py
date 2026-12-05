"""2. 혜택 탐색 에이전트 (RAG).

1) 사용자 프로필·저축 목표로 검색 쿼리를 만든다 (프로필 쿼리, 목표 쿼리).
1-1) 자산형성 쿼리는 늘 함께 쓴다 (저축 코치).
2) 청년정책을 벡터 검색한다 (Vertex AI 임베딩 + BigQuery VECTOR_SEARCH, MCP 도구 search_policies).
3) 나이 범위는 코드가 판정하고, 나머지 자격 조건은 Gemini 가 정책 원문과 프로필을 대조해
   "받을 수 있음(eligible) / 확인 필요(needs_check) / 해당 없음(ineligible)"으로 판정한다.

월 환산 혜택 금액은 원문에 월 단위 금액이 적힌 경우(예: 월세 월 20만 원)만 쓰고,
대출·이자 지원처럼 월 금액이 정해지지 않은 혜택은 0 으로 둔다 (플래너가 행동으로 넣지 않는다).
"""

import logging
import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

from pydantic import HttpUrl, TypeAdapter, ValidationError

from agents import policy_rules, policy_savings
from agents.llm import LLMError
from agents.narration import won
from agents.schemas import (
    Benefit,
    BenefitInput,
    BenefitSearchResult,
    BenefitType,
    Eligibility,
    PolicyDoc,
    PolicyRequirements,
    UserProfile,
)

SEOUL = ZoneInfo("Asia/Seoul")

logger = logging.getLogger(__name__)

TOP_K = 6  # 쿼리마다 찾는 정책 수
MAX_JUDGED = 9  # Gemini 가 판정하는 정책 수 (쿼리별 결과를 번갈아 합친 앞쪽)
# 검색 순위와 상관없이 늘 판정하는 핵심 전국 사업 (정책 ID → 이름). 판정 목록 맨 앞에 들어간다
CORE_POLICY_IDS = {
    "20260605005400113228": "청년미래적금",
}
MAX_MONTHLY_VALUE = 1_000_000
ORDER = {Eligibility.ELIGIBLE: 0, Eligibility.NEEDS_CHECK: 1, Eligibility.INELIGIBLE: 2}
_URL = TypeAdapter(HttpUrl)
# 온통청년 정책 상세 페이지. 원본의 신청 URL 은 307개 중 75개가 기관 메인 페이지라(12/5 확인)
# 그 사업의 공고를 바로 보려면 정책번호로 이 주소를 만든다
YOUTHCENTER_DETAIL = "https://www.youthcenter.go.kr/youthPolicy/ythPlcyTotalSearch/ythPlcyDetail/{}"
_POLICY_NO = re.compile(r"\d{20}")


def detail_url(benefit_id: str) -> HttpUrl | None:
    """온통청년 정책번호(숫자 20자리)면 상세 페이지 주소. 직접 만든 혜택이면 None."""
    return _url(YOUTHCENTER_DETAIL.format(benefit_id)) if _POLICY_NO.fullmatch(benefit_id) else None


ASSET_QUERY = "제주 청년 자산형성 적금 저축 정부 매칭 지원 (재형저축, 도약계좌, 내일저축계좌)"


def search_queries(inp: BenefitInput) -> tuple[str, str, str]:
    """프로필 쿼리(어떤 청년인가), 목표 쿼리(무엇이 필요한가), 자산형성 쿼리(저축을 도와주는 정책).

    돈오름은 저축 코치라 자산형성 정책은 목표와 상관없이 늘 찾는다.
    """
    p = inp.profile
    profile_query = (
        f"제주 {p.region} 거주 {p.age}세 {p.employment_type} {p.job} 청년, "
        f"월 소득 {won(p.monthly_net_income)}, {p.housing_type}"
        # 주거가 '원룸 월세'면 '월세'를 다시 붙이지 않는다
        + (
            f"{'' if p.housing_type.endswith('월세') else ' 월세'} {won(p.monthly_rent)}"
            if p.monthly_rent
            else ""
        )
    )
    goal_query = f"청년 {inp.query or '저축'} 지원 (주거비·보증금·대출 이자)"
    return profile_query, goal_query, ASSET_QUERY


# 같은 사업의 연도별·기관별 공고를 하나로 묶을 때 이름에서 지우는 말
_NAME_NOISE = re.compile(
    r"\([^)]*\)|\[[^\]]*\]|\d+\s*년|\s+|사업|운영|한시|특별|지원|모집|공고|제\d+차"
)


def program_key(name: str) -> str:
    """같은 사업이면 같은 키 (괄호·연도·'사업'·'운영'·'지원' 같은 말을 뺀 이름).

    예: '(국토부) 26년 청년월세 지원사업'·'청년월세 한시 특별지원' → '청년월세',
    '청년내일저축계좌사업'·'청년내일저축계좌 운영' → '청년내일저축계좌'.
    """
    key = _NAME_NOISE.sub("", name)
    if not key:
        key = re.sub(r"\s+|사업|운영|지원", "", name)
    return key


def merge(*results: list[PolicyDoc]) -> list[PolicyDoc]:
    """쿼리별 결과를 순위대로 번갈아 합친다. 같은 사업(연도별·기관별 공고)은 하나만.

    거리로만 정렬하면 한 쿼리(예: 목표 쿼리의 전국 대출 상품) 결과가 상위를 다 차지해,
    프로필 쿼리로 찾은 제주 정책이 판정 대상에서 빠진다.
    같은 사업이 여러 건이면 먼저 나온 자리에, 사업 기간이 가장 늦게 끝나는(최신) 공고를 둔다.
    """
    merged: list[PolicyDoc] = []
    index: dict[str, int] = {}
    for rank in range(max((len(r) for r in results), default=0)):
        for docs in results:
            if rank >= len(docs):
                continue
            doc = docs[rank]
            key = program_key(doc.name)
            if key not in index:
                index[key] = len(merged)
                merged.append(doc)
            elif _newer(doc, merged[index[key]]):
                merged[index[key]] = doc
    return merged


def _newer(a: PolicyDoc, b: PolicyDoc) -> bool:
    """a 의 사업 기간이 b 보다 늦게 끝나는지 (끝나는 날이 없으면 비교하지 않는다)."""
    return a.biz_end is not None and b.biz_end is not None and a.biz_end > b.biz_end


# 온통청년 데이터에는 진행 중으로 남아 있지만 신규 가입이 끝난 정책 (정책 ID → 이유).
# 청년도약계좌: 2025-12-31 신규 가입 종료, 후속 상품 청년미래적금 (2026-06 출시)
# https://www.tossbank.com/articles/41039
CLOSED_TO_NEW = {
    "20250618005400111001": "2025년 12월 31일 신규 가입 종료 (후속 상품: 청년미래적금)",
}


def judge(
    inp: BenefitInput, docs: list[PolicyDoc], query: str = "", today: date | None = None
) -> BenefitSearchResult:
    """찾은 정책의 자격을 판정한다. 모두 코드 규칙이라 같은 입력이면 늘 같은 결과다.

    - 나이·신규 가입 종료는 코드
    - 나머지 조건은 미리 구조화한 정책 조건(PolicyDoc.requirements)을 프로필과 비교한다
      (agents.policy_rules.evaluate). 구조화가 없는 정책만 이때 Gemini 로 구조화한다.
    - 구조화에 실패한 정책은 '확인 필요'
    """
    docs = docs[:MAX_JUDGED]
    age_failed = {d.policy_id for d in docs if not _age_ok(d, inp.profile.age)}
    to_judge = [
        d
        for d in docs
        if d.policy_id not in age_failed
        and d.policy_id not in CLOSED_TO_NEW
        and not enrolled_in(d.name, inp.profile)
    ]
    requirements = {d.policy_id: d.requirements for d in to_judge if d.requirements}
    missing = [d for d in to_judge if d.policy_id not in requirements]
    if missing:
        try:
            requirements |= policy_rules.extract(missing)
        except LLMError as exc:
            logger.warning("정책 조건 구조화 실패 (%d건): %s", len(missing), exc)
    ratio = income_ratio(inp.profile)
    benefits = []
    for doc in docs:
        if enrolled_in(doc.name, inp.profile):
            benefits.append(_enrolled(doc))
        elif doc.policy_id in CLOSED_TO_NEW:
            benefits.append(_closed(doc))
        elif doc.policy_id in age_failed:
            benefits.append(_age_ineligible(doc))
        elif doc.policy_id in requirements:
            benefits.append(_judged(doc, requirements[doc.policy_id], inp.profile, ratio))
        else:
            benefits.append(_needs_check(doc))
    benefits = [_with_application_note(b, today) for b in benefits]
    benefits.sort(key=lambda b: (ORDER[b.eligibility], -b.estimated_monthly_value))
    return BenefitSearchResult(
        user_id=inp.profile.user_id,
        benefits=benefits,
        query=query,
        income_basis=income_basis(inp.profile),
        ai_explained=all(d.policy_id in requirements for d in to_judge),
        collected_at=collected_at(docs),
    )


def collected_at(docs: list[PolicyDoc]) -> date | None:
    """정책 정보를 수집한 날 (가장 최근 수집, 서울 기준)."""
    times = [d.ingested_at for d in docs if d.ingested_at]
    return max(times).astimezone(SEOUL).date() if times else None


def _day(text: str | None) -> date | None:
    """온통청년 수정 시각 원문('2026-11-05 17:16:25', '20261105') → 날짜. 못 읽으면 None."""
    digits = re.sub(r"\D", "", text or "")[:8]
    try:
        return datetime.strptime(digits, "%Y%m%d").date() if len(digits) == 8 else None
    except ValueError:
        return None


def _judged(
    doc: PolicyDoc, req: PolicyRequirements, profile: UserProfile, ratio: int | None
) -> Benefit:
    eligibility, unmet = policy_rules.evaluate(req, profile, ratio, jeju_only=doc.scope == "jeju")
    return _benefit(
        doc,
        eligibility=eligibility,
        benefit_type=BenefitType.LOAN if _is_loan(doc) else req.benefit_type,
        value=min(req.monthly_value, MAX_MONTHLY_VALUE),
        related=req.related_categories,
        conditions=req.conditions,
        unmet=unmet,
    )


def _with_application_note(benefit: Benefit, today: date | None) -> Benefit:
    """자격과 별개로 지금 신청할 수 없는 정책(모집 기간이 지난 청년미래적금 등)에 안내를 붙인다."""
    if benefit.eligibility == Eligibility.INELIGIBLE:
        return benefit
    note = policy_savings.application_note(benefit.benefit_id, today)
    return benefit.model_copy(update={"application_note": note}) if note else benefit


# 온통청년에 '지원 나이: 제한 없음'으로 등록됐지만 원문에도 나이가 없는 정책의 나이 조건.
# - 청년전용 보증부 월세대출: 주택도시기금 상품 안내 기준 만 19~34세 무주택 단독세대주
# - 청년미래적금: 만 19~34세 (병역 이행 기간은 나이에서 빼 준다. 병역은 프로필로 알 수 없어
#   만 35세 이상은 '해당 없음'으로 두고 이유에 나이 조건을 밝힌다)
# 12/3 확인: 정책 ID·이름은 youth_policies 표, 나이는 은행(하나은행 상품 안내)·지자체(경기도
# 주거포털) 보증부 월세대출 안내와 청년미래적금 안내(KB 등)가 모두 만 19~34세. 정책이 바뀌면 고친다
KNOWN_AGES: dict[str, tuple[int, int]] = {
    "20240109005400100005": (19, 34),
    "20260605005400113228": (19, 34),
}
# 원문의 '만 19~34세' 같은 범위. 아이 나이(만 0~5세 등)는 빼려고 14~45세 범위만 쓴다
_AGE_RANGE = re.compile(r"만\s*(\d{1,2})\s*세?\s*(?:이상)?\s*[~∼\-]\s*(?:만\s*)?(\d{1,2})\s*세")
_ADULT_AGES = range(14, 46)


def age_range(doc: PolicyDoc) -> tuple[int, int] | None:
    """정책의 나이 조건 (이상, 이하). 없으면 None.

    1. 온통청년의 나이 칸
    2. 나이 칸이 '제한 없음'이면 KNOWN_AGES, 그다음 원문의 '만 N~M세' (청년 전월세 대출보증 등).
       범위가 여럿이면(일반·차상위 등) 가장 넓게 잡는다 (잘못 빼지 않게)
    """
    if doc.min_age is not None or doc.max_age is not None:
        return (doc.min_age or 0, doc.max_age or 200)
    if doc.policy_id in KNOWN_AGES:
        return KNOWN_AGES[doc.policy_id]
    text = " ".join(
        t or "" for t in (doc.name, doc.description, doc.support, doc.extra_qualification)
    )
    found = [
        (int(a), int(b))
        for a, b in _AGE_RANGE.findall(text)
        if int(a) in _ADULT_AGES and int(b) in _ADULT_AGES and int(a) < int(b)
    ]
    if not found:
        return None
    return min(a for a, _ in found), max(b for _, b in found)


def _age_ok(doc: PolicyDoc, age: int) -> bool:
    ages = age_range(doc)
    return ages is None or ages[0] <= age <= ages[1]


# 2026년 기준 중위소득 (원/월, 보건복지부 고시 2025-07-31, 정책브리핑
# https://www.korea.kr/briefing/policyBriefingView.do?newsId=148953762 ). 해가 바뀌면 고친다
MEDIAN_INCOME_2026 = {
    1: 2_564_238,
    2: 4_199_292,
    3: 5_359_036,
    4: 6_494_738,
    5: 7_556_719,
    6: 8_555_952,
}


def _household_income(profile: UserProfile) -> tuple[int, str] | None:
    """(가구 월 소득, 근거). 가구 월 소득이 있으면 그것, 1인 가구면 본인 실수령액.

    여러 명이 사는데 가구 월 소득을 모르면 None.
    """
    if profile.household_size not in MEDIAN_INCOME_2026:
        return None
    if profile.household_income is not None:
        return profile.household_income, "가구 월 소득"
    if profile.household_size == 1:
        return profile.monthly_net_income, "1인 가구라 본인 실수령액"
    return None


def income_ratio(profile: UserProfile) -> int | None:
    """가구 소득 ÷ 가구원 수별 기준 중위소득 (%, 반올림). 알 수 없으면 None."""
    found = _household_income(profile)
    if found is None:
        return None
    return round(found[0] / MEDIAN_INCOME_2026[profile.household_size] * 100)


def income_basis(profile: UserProfile) -> str | None:
    """가구 소득 비율(약 N%)을 어떻게 구했는지 한 줄 (화면에 판정 근거로 보여 준다)."""
    found = _household_income(profile)
    ratio = income_ratio(profile)
    if found is None or ratio is None:
        return None
    income, _ = found
    size = profile.household_size
    median = won(MEDIAN_INCOME_2026[size])
    if profile.household_income is None:
        source = f"1인 가구라 본인 실수령액 월 {won(income)}"
        caveat = "실수령액 기준이라 실제 소득 인정액과 다를 수 있어요."
    else:
        with_parents = "본가" in (profile.housing_type or "")
        family = "부모" if with_parents else "함께 사는 가족"
        source = (
            f"{'본가 거주 ' if with_parents else ''}{size}인 가구, "
            f"{family} 소득을 합친 가구 월 소득 {won(income)}(가정)"
        )
        caveat = "가정한 가구 소득이라 실제 판정과 다를 수 있어요."
    return (
        f"가구 소득 판정 기준: {source} ÷ 2026년 {size}인 기준 중위소득 {median} "
        f"= 약 {ratio}%. {caveat}"
    )


def _age_ineligible(doc: PolicyDoc) -> Benefit:
    low, high = age_range(doc) or (0, 200)
    age = f"만 {low}~{high if high < 200 else '제한 없음'}세"
    return _benefit(
        doc,
        eligibility=Eligibility.INELIGIBLE,
        benefit_type=_type_of(doc),
        value=0,
        related=[],
        conditions=[f"{age} 대상"],
        unmet=[f"나이 조건({age}) 밖"],
    )


ENROLLED_NOTE = "이미 가입해 넣고 있어요"


def enrolled_in(name: str, profile: UserProfile) -> bool:
    """이미 가입한 정책 적금인지 (정책 이름에 가입한 상품 이름이 들어 있으면)."""
    return any(saving in name for saving in profile.enrolled_savings)


def _enrolled(doc: PolicyDoc) -> Benefit:
    """이미 가입한 정책: 다시 신청하라고 하지 않게 '해당 없음'으로 (이유에 가입 중이라고)."""
    return _benefit(
        doc,
        eligibility=Eligibility.INELIGIBLE,
        benefit_type=_type_of(doc),
        value=0,
        related=[],
        conditions=[c for c in (doc.income_condition, doc.extra_qualification) if c][:2],
        unmet=[ENROLLED_NOTE],
    )


def _closed(doc: PolicyDoc) -> Benefit:
    return _benefit(
        doc,
        eligibility=Eligibility.INELIGIBLE,
        benefit_type=_type_of(doc),
        value=0,
        related=[],
        conditions=[c for c in (doc.income_condition, doc.extra_qualification) if c][:2],
        unmet=[CLOSED_TO_NEW[doc.policy_id]],
    )


def _needs_check(doc: PolicyDoc) -> Benefit:
    return _benefit(
        doc,
        eligibility=Eligibility.NEEDS_CHECK,
        benefit_type=_type_of(doc),
        value=0,
        related=[],
        conditions=[c for c in (doc.income_condition, doc.extra_qualification) if c][:2],
        unmet=["자격 조건 확인 필요"],
    )


def _benefit(
    doc: PolicyDoc,
    *,
    eligibility: Eligibility,
    benefit_type: BenefitType,
    value: int,
    related: list[str],
    conditions: list[str],
    unmet: list[str],
) -> Benefit:
    return Benefit(
        benefit_id=doc.policy_id,
        name=" ".join(doc.name.split()),
        provider=doc.supervising_org or "",
        benefit_type=benefit_type,
        eligibility=eligibility,
        estimated_monthly_value=value,
        related_categories=related,
        conditions=conditions or ["원문 확인 필요"],
        unmet_conditions=unmet,
        # 신청 URL 이 없으면 참고 사이트 (예: 청년 전월세 대출보증 → 주택금융공사)
        apply_url=_url(doc.apply_url) or _url(_with_scheme(doc.ref_url)),
        detail_url=detail_url(doc.policy_id),
        source_updated_at=_day(doc.updated_at),
        source=f"온통청년 정책 {doc.policy_id} ({'제주' if doc.scope == 'jeju' else '전국'}"
        + (f", 사업 종료 {doc.biz_end}" if doc.biz_end else "")
        + ")",
    )


# '보증금'(전세 보증금 지원 등)은 대출이 아니다
_LOAN = re.compile(r"대출|보증(?!금)")


def _is_loan(doc: PolicyDoc) -> bool:
    """대출·보증 상품인지 (이름으로 판단. 자격이 맞아도 금융기관 심사가 있어 따로 보여 준다)."""
    return bool(_LOAN.search(doc.name))


def _type_of(doc: PolicyDoc) -> BenefitType:
    if _is_loan(doc):
        return BenefitType.LOAN
    text = f"{doc.category} {doc.subcategory} {doc.name}"
    if "주거" in text or "월세" in text or "전세" in text:
        return BenefitType.HOUSING
    if any(k in text for k in ("적금", "저축", "자산", "도약", "계좌")):
        return BenefitType.ASSET_MATCHING
    return BenefitType.OTHER


def _with_scheme(value: str | None) -> str | None:
    """'www.hf.go.kr' 처럼 scheme 없이 적힌 주소에 https:// 를 붙인다."""
    if not value or not value.strip():
        return None
    value = value.strip()
    return value if "://" in value else f"https://{value}"


def _url(value: str | None) -> HttpUrl | None:
    if not value:
        return None
    try:
        return _URL.validate_python(value.strip())
    except ValidationError:
        return None
