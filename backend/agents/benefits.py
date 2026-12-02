"""2. 혜택 탐색 에이전트 (RAG).

1) 사용자 프로필·저축 목표로 검색 쿼리를 만든다 (프로필 쿼리, 목표 쿼리).
1-1) 자산형성 쿼리는 늘 함께 쓴다 (저축 코치).
2) 청년정책을 벡터 검색한다 (Vertex AI 임베딩 + BigQuery VECTOR_SEARCH, MCP 도구 search_policies).
3) 나이 범위는 코드가 판정하고, 나머지 자격 조건은 Gemini 가 정책 원문과 프로필을 대조해
   "받을 수 있음(eligible) / 확인 필요(needs_check) / 해당 없음(ineligible)"으로 판정한다.

월 환산 혜택 금액은 원문에 월 단위 금액이 적힌 경우(예: 월세 월 20만 원)만 쓰고,
대출·이자 지원처럼 월 금액이 정해지지 않은 혜택은 0 으로 둔다 (플래너가 행동으로 넣지 않는다).
"""

import json
import logging
import re
from datetime import date

from pydantic import Field, HttpUrl, TypeAdapter, ValidationError

from agents import policy_savings
from agents.llm import LLMError, generate_json
from agents.narration import won
from agents.schemas import (
    Benefit,
    BenefitInput,
    BenefitSearchResult,
    BenefitType,
    Contract,
    Eligibility,
    PolicyDoc,
    UserProfile,
)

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

SYSTEM = """너는 청년정책 자격 심사관이다. 정책 원문과 사용자 정보만 보고 판정한다. 추측하지 않는다.
- eligible: 원문의 자격 조건(나이·거주지·소득·고용·주거 등)을
  사용자 정보로 모두 충족한다고 확인됨
- needs_check: 사용자 정보로 확인할 수 없는 조건이 남음
  (소득 기준 중위소득 %, 무주택 여부, 혼인 여부 등)
- ineligible: 사용자 정보로 명백히 충족하지 못함
  (예: 신혼부부 전용인데 미혼, 대학생 전용인데 직장인)
- 소득 기준(중위소득 N% 이하)은 사용자 정보의 '가구 소득 ÷ 기준 중위소득' 비율로 판정하고,
  그 N 을 median_income_limit 에 적는다 (코드가 비율과 다시 비교한다).
  비율이 기준보다 10%p 넘게 낮으면 충족, 10%p 넘게 높으면 미충족,
  그 사이거나 비율이 없으면 확인 필요.
  원가구(부모) 소득처럼 사용자 정보에 없는 소득 기준은 확인 필요.
- benefit_type: 대출·보증 상품(전세자금 대출, 월세 대출, 대출 보증 등)은 loan.
  loan 의 eligible 은 '신청 자격이 맞음'이라는 뜻이다 (대출 여부는 금융기관 심사).
- 개인 소득 상한(예: 총급여 얼마 이하)은 '본인 연 소득(추정)'으로 판정한다.
  상한의 절반보다 낮으면 충족으로 본다 (실수령액 기준이라 세전 총급여는 조금 더 많다).
- conditions: 핵심 자격 조건 요약 2~4개.
- unmet_conditions: 못 채웠거나 확인이 필요한 조건 (eligible 이면 빈 목록)
- estimated_monthly_value: 원문에 월 단위 지원 금액이 적혀 있을 때만 원 단위로
  (예: 월 20만 원 → 200000). 대출·이자 지원·일시금·금액 미기재면 0.
- related_categories: 이 혜택이 줄여 주는 지출 카테고리 (주거, 교통, 식비, 통신, 교육 등)"""


class PolicyJudgement(Contract):
    policy_no: int = Field(ge=1, description="정책 번호")
    eligibility: Eligibility
    benefit_type: BenefitType
    estimated_monthly_value: int = Field(ge=0, description="원문에 적힌 월 지원 금액(원), 없으면 0")
    related_categories: list[str] = Field(default_factory=list)
    conditions: list[str] = Field(description="핵심 자격 조건 요약")
    unmet_conditions: list[str] = Field(default_factory=list)
    median_income_limit: int | None = Field(
        default=None,
        ge=1,
        le=500,
        description=(
            "원문의 소득 조건이 '(청년 본인) 가구 기준 중위소득 N% 이하'면 N. "
            "없거나 원가구(부모)·도시근로자 월평균 소득 기준이면 null"
        ),
    )


class BenefitJudgements(Contract):
    policies: list[PolicyJudgement]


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
    """찾은 정책의 자격을 판정한다. 나이는 코드, 나머지는 Gemini (실패하면 모두 '확인 필요')."""
    docs = docs[:MAX_JUDGED]
    age_failed = {d.policy_id for d in docs if not _age_ok(d, inp.profile.age)}
    to_judge = [
        d for d in docs if d.policy_id not in age_failed and d.policy_id not in CLOSED_TO_NEW
    ]

    judgements = _judge_with_gemini(inp.profile, to_judge) if to_judge else {}
    ratio = income_ratio(inp.profile)
    benefits = []
    for doc in docs:
        if doc.policy_id in CLOSED_TO_NEW:
            benefits.append(_closed(doc))
        elif doc.policy_id in age_failed:
            benefits.append(_age_ineligible(doc))
        elif doc.policy_id in judgements:
            benefits.append(_from_judgement(doc, _income_rule(judgements[doc.policy_id], ratio)))
        else:
            benefits.append(_needs_check(doc))
    benefits = [_with_application_note(b, today) for b in benefits]
    benefits.sort(key=lambda b: (ORDER[b.eligibility], -b.estimated_monthly_value))
    return BenefitSearchResult(
        user_id=inp.profile.user_id,
        benefits=benefits,
        query=query,
        income_basis=income_basis(inp.profile),
        ai_explained=bool(judgements) or not to_judge,
    )


def _with_application_note(benefit: Benefit, today: date | None) -> Benefit:
    """자격과 별개로 지금 신청할 수 없는 정책(모집 기간이 지난 청년미래적금 등)에 안내를 붙인다."""
    if benefit.eligibility == Eligibility.INELIGIBLE:
        return benefit
    note = policy_savings.application_note(benefit.benefit_id, today)
    return benefit.model_copy(update={"application_note": note}) if note else benefit


def _age_ok(doc: PolicyDoc, age: int) -> bool:
    low = doc.min_age if doc.min_age is not None else 0
    high = doc.max_age if doc.max_age is not None else 200
    return low <= age <= high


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


# 비율이 기준과 이만큼(%p) 안으로 가까우면 확인 필요 (실수령액 추정이라 오차가 있다)
INCOME_MARGIN = 10


def _income_rule(j: PolicyJudgement, ratio: int | None) -> PolicyJudgement:
    """중위소득 기준을 코드로 다시 판정한다 (Gemini 판정이 매번 흔들리지 않게).

    - 비율이 기준보다 INCOME_MARGIN 넘게 높으면 해당 없음
    - 넘게 낮으면 소득 조건은 충족: 남은 미충족 조건이 없으면 받을 수 있음
    - 그 사이면 확인 필요
    """
    limit = j.median_income_limit
    if limit is None or ratio is None:
        return j
    others = [u for u in j.unmet_conditions if "중위소득" not in u or "원가구" in u]
    label = f"가구 기준 중위소득 {limit}% 이하 (현재 약 {ratio}%)"
    if ratio > limit + INCOME_MARGIN:
        eligibility, unmet = Eligibility.INELIGIBLE, [label, *others]
    elif ratio < limit - INCOME_MARGIN:
        # 남은 미충족 조건이 소득뿐이었으면 받을 수 있음. 다른 조건이 남았으면 원래 판정 유지
        income_only = bool(j.unmet_conditions) and not others
        if j.eligibility == Eligibility.ELIGIBLE:
            eligibility = Eligibility.NEEDS_CHECK if others else Eligibility.ELIGIBLE
        else:
            eligibility = Eligibility.ELIGIBLE if income_only else j.eligibility
        unmet = others
    else:
        eligibility = (
            j.eligibility if j.eligibility == Eligibility.INELIGIBLE else Eligibility.NEEDS_CHECK
        )
        unmet = [*others, f"{label}: 기준과 가까워 확인 필요"]
    return j.model_copy(update={"eligibility": eligibility, "unmet_conditions": unmet})


def _income_facts(profile: UserProfile) -> dict[str, str]:
    """가구원 수를 알면 기준 중위소득과 가구 소득 비율(코드 계산)을 준다. 모르면 '정보 없음'.

    가구 소득 = 가구 월 소득이 있으면 그것, 1인 가구면 본인 실수령액.
    여러 명이 사는데 가구 소득을 모르면 비율을 주지 않는다
    (본인 소득만으로는 가구 기준을 알 수 없다).
    """
    size = profile.household_size
    if not size or size not in MEDIAN_INCOME_2026:
        return {"소득 분위": "정보 없음"}
    median = MEDIAN_INCOME_2026[size]
    facts = {"가구 기준 중위소득(2026)": f"{size}인 가구 월 {won(median)}"}
    if profile.household_income is not None:
        facts["가구 월 소득"] = won(profile.household_income)
    found, ratio = _household_income(profile), income_ratio(profile)
    if found is None or ratio is None:
        facts["가구 소득 ÷ 기준 중위소득"] = "정보 없음 (다른 가구원 소득을 모름)"
        return facts
    basis = found[1]
    facts["가구 소득 ÷ 기준 중위소득"] = (
        f"약 {ratio}% ({basis} 기준 추정. 기준과 10%p 안으로 가까우면 확인 필요로 판정)"
    )
    return facts


def _homeless(housing: str) -> str:
    """주거 형태로 본 무주택 여부 (본가는 부모 소유일 수 있어 단정하지 않는다)."""
    if any(word in housing for word in ("월세", "전세", "임대", "행복주택")):
        return "본인 명의 주택 없음 (세입자)"
    if housing == "자가":
        return "주택 있음 (자가)"
    return "정보 없음"


def _judge_with_gemini(profile: UserProfile, docs: list[PolicyDoc]) -> dict[str, PolicyJudgement]:
    facts = {
        "사용자": {
            "나이": profile.age,
            "거주지": profile.region,
            "직업": profile.job,
            "고용형태": profile.employment_type,
            "월 실수령액": won(profile.monthly_net_income),
            "본인 연 소득(추정)": f"{won(profile.monthly_net_income * 12)} (월 실수령액 × 12)",
            "주거": profile.housing_type,
            "월세": won(profile.monthly_rent) if profile.monthly_rent else "정보 없음",
            "자가용": profile.has_car,
            "혼인": profile.marital_status or "정보 없음",
            "가구원 수": f"{profile.household_size}명" if profile.household_size else "정보 없음",
            "무주택 여부": _homeless(profile.housing_type),
            **_income_facts(profile),
        },
        "정책": [
            {
                "policy_no": i + 1,
                "정책명": d.name,
                "분야": f"{d.category} > {d.subcategory}",
                "대상 지역": "제주" if d.scope == "jeju" else "전국",
                "나이": f"{d.min_age or '제한 없음'}~{d.max_age or '제한 없음'}",
                "소득 조건": d.income_condition,
                "정책 설명": d.description,
                "지원 내용": d.support,
                "추가 자격 조건": d.extra_qualification,
                "참여 제한 대상": d.excluded_target,
            }
            for i, d in enumerate(docs)
        ],
    }
    prompt = "각 정책에 대해 사용자의 자격을 판정하라.\n\n" + json.dumps(
        facts, ensure_ascii=False, indent=2
    )
    try:
        result = generate_json(prompt, BenefitJudgements, system=SYSTEM, temperature=0)
    except LLMError as exc:
        logger.warning("혜택 자격 판정 실패: %s", exc)
        return {}
    return {
        docs[j.policy_no - 1].policy_id: j for j in result.policies if 1 <= j.policy_no <= len(docs)
    }


def _from_judgement(doc: PolicyDoc, j: PolicyJudgement) -> Benefit:
    unmet = j.unmet_conditions
    if j.eligibility != Eligibility.ELIGIBLE and not unmet:
        unmet = ["자격 조건 확인 필요"]
    if j.eligibility == Eligibility.ELIGIBLE:
        unmet = []
    return _benefit(
        doc,
        eligibility=j.eligibility,
        benefit_type=BenefitType.LOAN if _is_loan(doc) else j.benefit_type,
        value=min(j.estimated_monthly_value, MAX_MONTHLY_VALUE),
        related=j.related_categories,
        conditions=j.conditions,
        unmet=unmet,
    )


def _age_ineligible(doc: PolicyDoc) -> Benefit:
    age = f"만 {doc.min_age or 0}~{doc.max_age or '제한 없음'}세"
    return _benefit(
        doc,
        eligibility=Eligibility.INELIGIBLE,
        benefit_type=_type_of(doc),
        value=0,
        related=[],
        conditions=[f"{age} 대상"],
        unmet=[f"나이 조건({age}) 밖"],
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
