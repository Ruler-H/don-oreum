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

from pydantic import Field, HttpUrl, TypeAdapter, ValidationError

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
        + (f" 월세 {won(p.monthly_rent)}" if p.monthly_rent else "")
    )
    goal_query = f"청년 {inp.query or '저축'} 지원 (주거비·보증금·대출 이자)"
    return profile_query, goal_query, ASSET_QUERY


def merge(*results: list[PolicyDoc]) -> list[PolicyDoc]:
    """쿼리별 결과를 순위대로 번갈아 합친다. 같은 이름(연도별 공고)은 먼저 나온 하나만.

    거리로만 정렬하면 한 쿼리(예: 목표 쿼리의 전국 대출 상품) 결과가 상위를 다 차지해,
    프로필 쿼리로 찾은 제주 정책이 판정 대상에서 빠진다.
    """
    merged: list[PolicyDoc] = []
    seen: set[str] = set()
    for rank in range(max((len(r) for r in results), default=0)):
        for docs in results:
            if rank < len(docs):
                key = " ".join(docs[rank].name.split())
                if key not in seen:
                    seen.add(key)
                    merged.append(docs[rank])
    return merged


def judge(inp: BenefitInput, docs: list[PolicyDoc], query: str = "") -> BenefitSearchResult:
    """찾은 정책의 자격을 판정한다. 나이는 코드, 나머지는 Gemini (실패하면 모두 '확인 필요')."""
    docs = docs[:MAX_JUDGED]
    age_failed = {d.policy_id for d in docs if not _age_ok(d, inp.profile.age)}
    to_judge = [d for d in docs if d.policy_id not in age_failed]

    judgements = _judge_with_gemini(inp.profile, to_judge) if to_judge else {}
    benefits = []
    for doc in docs:
        if doc.policy_id in age_failed:
            benefits.append(_age_ineligible(doc))
        elif doc.policy_id in judgements:
            benefits.append(_from_judgement(doc, judgements[doc.policy_id]))
        else:
            benefits.append(_needs_check(doc))
    benefits.sort(key=lambda b: (ORDER[b.eligibility], -b.estimated_monthly_value))
    return BenefitSearchResult(
        user_id=inp.profile.user_id,
        benefits=benefits,
        query=query,
        ai_explained=bool(judgements) or not to_judge,
    )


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


def _income_facts(profile: UserProfile) -> dict[str, str]:
    """가구원 수를 알면 기준 중위소득과 월 소득 비율(코드 계산)을 준다. 모르면 '정보 없음'."""
    size = profile.household_size
    if not size or size not in MEDIAN_INCOME_2026:
        return {"소득 분위": "정보 없음"}
    median = MEDIAN_INCOME_2026[size]
    ratio = round(profile.monthly_net_income / median * 100)
    return {
        "가구 기준 중위소득(2026)": f"{size}인 가구 월 {won(median)}",
        "월 소득 ÷ 기준 중위소득": (
            f"약 {ratio}% (본인 실수령액 기준 추정. 기준과 10%p 안으로 가까우면 확인 필요로 판정)"
        ),
    }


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
        benefit_type=j.benefit_type,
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
        apply_url=_url(doc.apply_url),
        source=f"온통청년 정책 {doc.policy_id} ({'제주' if doc.scope == 'jeju' else '전국'}"
        + (f", 사업 종료 {doc.biz_end}" if doc.biz_end else "")
        + ")",
    )


def _type_of(doc: PolicyDoc) -> BenefitType:
    text = f"{doc.category} {doc.subcategory} {doc.name}"
    if "주거" in text or "월세" in text or "전세" in text:
        return BenefitType.HOUSING
    if any(k in text for k in ("적금", "저축", "자산", "도약", "계좌")):
        return BenefitType.ASSET_MATCHING
    return BenefitType.OTHER


def _url(value: str | None) -> HttpUrl | None:
    if not value:
        return None
    try:
        return _URL.validate_python(value.strip())
    except ValidationError:
        return None
