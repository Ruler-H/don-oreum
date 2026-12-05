"""청년정책 자격 조건: 정책마다 한 번 구조화(Gemini)하고, 사용자 판정은 코드가 한다.

예전에는 요청마다 Gemini 가 사용자 정보와 원문을 함께 보고 자격을 판정해, 같은 정책이
실행마다 '해당 없음'↔'확인 필요'로 바뀌었다 (예: 3만원 주택, 미혼인데 확인 필요).

- extract: 정책 원문 → PolicyRequirements (사용자 정보 없이). 배치 명령
  (manage.py extract_policy_requirements)이 BigQuery policy_requirements 에 미리 적재하고,
  없는 정책만 판정 때 추출한다.
- evaluate: PolicyRequirements + 프로필 → (자격, 미충족·확인 필요 조건). 같은 입력이면 늘 같은 결과.
  혼인·주거(부모와 따로 사는지·무주택)·고용·지역·소득(가구 중위소득, 본인 연 소득)은 코드가 정하고,
  남은 조건(other_conditions) 중 직장 조건(중소기업 재직·도내 회사·고용보험)은 회사 규모·소재지로
  판정한다. 그래도 프로필로 알 수 없는 조건이 남으면 '확인 필요'. 회사가 해 줘야 하는 조건
  (employer_conditions: 숙소 제공·주거지원비 지급 등)은 늘 '확인 필요'.
"""

import json
import logging
import re
from collections.abc import Iterable

from pydantic import Field

from agents.llm import generate_json
from agents.narration import won
from agents.schemas import (
    BenefitType,
    Contract,
    Eligibility,
    PolicyDoc,
    PolicyRequirements,
    UserProfile,
)

logger = logging.getLogger(__name__)

BATCH = 6  # Gemini 한 번에 구조화하는 정책 수

SYSTEM = f"""너는 청년정책 공고를 구조화하는 분석가다. 원문에 있는 내용만 쓰고 추측하지 않는다.
사용자 정보는 없다. 정책마다 '누가 받을 수 있는가'를 아래 필드로 나눈다.

- benefit_type: {", ".join(t.value for t in BenefitType)}
  cash=현금성 지원금, transport=교통비, housing=월세·주거 지원,
  asset_matching=자산형성(적금·저축 매칭),
  loan=대출·보증(전세자금 대출, 월세 대출, 대출 보증), tax=세제, other=그 밖
- monthly_value: 원문에 월 단위 지원 금액이 있을 때만 원 단위 (월 20만 원 → 200000).
  대출·이자 지원·일시금·금액 미기재면 0.
- related_categories: 줄여 주는 지출 (주거, 교통, 식비, 통신, 교육, 금융 등)
- conditions: 핵심 자격 조건 요약 2~4개 (짧게)
- marital: 신혼부부·기혼·예비부부·자녀 출산·양육 가구 '전용'이면 married_or_parent, 아니면 any.
  '신혼부부 우대'처럼 우대만 하면 any.
- living_apart: '부모와 따로 거주', '독립 세대', '세대주', '세대 분리' 청년 대상이면 true
- homeless: 무주택자 대상이면 true
- public_rental: 공공임대주택(행복주택·국민임대 등) 입주자 '대상'이면 required,
  공공임대주택 입주자 '제외'면 excluded, 상관없으면 any
- employment: 재직자·근로자 대상 employed, 정규직 대상 regular, 미취업·구직자 대상 unemployed,
  대학생·재학생 대상 student, 자영업·소상공인·창업자 대상 self_employed, 제한 없으면 any
- region: 제주 안의 특정 시·읍·면 거주 조건이면 그 이름 (예: 서귀포시). 제주 전체·전국이면 null
- median_income_limit: '(청년 본인) 가구 기준 중위소득 N% 이하'면 N.
  원가구(부모) 기준·도시근로자 월평균 소득 기준이면 null 로 두고 other_conditions 에 적는다.
- personal_income_limit: 본인 연 소득(총급여) 상한이 있으면 원 단위 (연 7,000만 원 → 70000000).
  본인 월 급여 상한이면 × 12 한 연 금액 (월급여 382만 원 미만 → 45840000).
  본인·배우자 합산 연소득 상한도 여기에 쓴다
- other_conditions: 위 필드로 나타낼 수 없는, 신청자 본인이 갖춰야 하는 자격 조건만
  (예: 제주 중소기업 재직, 재직 기간, 원가구 소득 기준, 가구 합산 자산 기준, 도내 거주 기간,
  공공임대주택 계약 완료). 짧게 쓴다. 다음은 넣지 않는다:
  - 나이·지역·위 필드(혼인, 부모와 따로 거주·세대주, 무주택, 공공임대, 고용, 중위소득,
    본인 연 소득)로 이미 나타낸 조건
  - '또는'으로 이어진 다른 경로의 조건 (예: '총급여 7,500만 원 이하 또는 연매출 3억 원 이하
    소상공인'에서 소상공인 쪽). 근로자 경로를 기준으로 구조화한다
  - 신청자가 아니라 고를 주택·계약의 기준 (임차 주택 면적, 보증금·월세 상한, 주택 가격).
    이런 기준은 conditions 요약에만 쓴다
- employer_conditions: 신청자 본인이 아니라 다니는 회사·사업주가 갖추거나 해 줘야 받을 수 있는
  조건 (예: 회사가 숙소를 임차해 제공하거나 급여에 주거지원비를 포함해 지급,
  회사가 사업에 참여 신청, 회사가 청년을 새로 채용해 정규직으로 전환).
  지원금을 회사에 주는 사업이면 반드시 적는다.
  짧게 쓰고, '중소기업 재직'처럼 신청자의 재직 조건은 other_conditions 에 둔다
- exclusions: '…는 제외'처럼 참여 제한 대상 (연체자, 다른 사업 중복 수혜자, 외국인,
  금융소득종합과세 대상자 등). 공공임대주택 입주자 제외는 public_rental 로 쓰고 여기 넣지 않는다."""


class _Extracted(PolicyRequirements):
    policy_no: int = Field(ge=1, description="정책 번호")


class _Batch(Contract):
    policies: list[_Extracted]


def extract(docs: list[PolicyDoc]) -> dict[str, PolicyRequirements]:
    """정책 원문을 구조화한다 (사용자 정보 없이). Gemini 실패는 LLMError (호출한 쪽에서 처리)."""
    found: dict[str, PolicyRequirements] = {}
    for start in range(0, len(docs), BATCH):
        batch = docs[start : start + BATCH]
        result = generate_json(_prompt(batch), _Batch, system=SYSTEM, temperature=0)
        for item in result.policies:
            if 1 <= item.policy_no <= len(batch):
                data = item.model_dump(exclude={"policy_no"})
                found[batch[item.policy_no - 1].policy_id] = PolicyRequirements(**data)
    return found


def _prompt(docs: list[PolicyDoc]) -> str:
    policies = [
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
    ]
    return "각 정책의 자격 조건을 구조화하라.\n\n" + json.dumps(
        policies, ensure_ascii=False, indent=2
    )


# ---------------------------------------------------------------------------
# 판정 (코드)
# ---------------------------------------------------------------------------

# 가구 소득 비율이 기준과 이만큼(%p) 안으로 가까우면 확인 필요 (실수령액 추정이라 오차가 있다)
INCOME_MARGIN = 10
# 실수령액 × 12 를 세전 총급여로 볼 때의 여유 (실수령액은 세전의 약 80~90%)
NET_TO_GROSS = 0.8

PUBLIC_RENTAL_WORDS = ("행복주택", "공공임대", "국민임대", "영구임대", "임대주택")

EMPLOYMENT_LABELS = {
    "employed": "재직 중인 청년",
    "regular": "정규직",
    "unemployed": "미취업 청년",
    "student": "학생",
    "self_employed": "자영업자·소상공인",
}


def evaluate(
    req: PolicyRequirements, profile: UserProfile, ratio: int | None, *, jeju_only: bool = False
) -> tuple[Eligibility, list[str]]:
    """구조화된 조건을 프로필과 비교한다. (자격, 미충족 이유 또는 확인할 조건).

    jeju_only: 제주 정책 (대상 지역이 제주면 제주 거주자만).
    """
    failed: list[str] = []
    unsure: list[str] = []
    checks = list(_checks(req, profile, ratio))
    if jeju_only and not lives_in_jeju(profile.region):
        checks.insert(0, (False, f"제주 거주 청년 대상 (현재 {profile.region})"))
    for ok, reason in checks:
        if ok is False:
            failed.append(reason)
        elif ok is None:
            unsure.append(reason)
    for condition in remaining_conditions(req):
        ok, reasons = _employer(condition, profile)
        if ok is False:
            failed += reasons
        elif ok is None:
            unsure.append(f"{condition} 확인 필요")
    # 회사가 해 줘야 하는 조건 (숙소 제공·주거지원비 지급 등)은 사용자 정보로 알 수 없다.
    # '도내 중소기업'처럼 회사 규모·소재지로 알 수 있는 것만 위와 같이 판정한다
    for condition in req.employer_conditions:
        ok, reasons = _employer(condition, profile)
        if ok is False:
            failed += reasons
        elif ok is None:
            unsure.append(f"{condition} 확인 필요")
    # 같은 조건이 기존 조건과 회사 쪽 조건에 겹쳐 오면 이유를 한 번만
    if failed:
        return Eligibility.INELIGIBLE, list(dict.fromkeys(failed))
    if unsure:
        return Eligibility.NEEDS_CHECK, list(dict.fromkeys(unsure))
    return Eligibility.ELIGIBLE, []


def lives_in_jeju(region: str) -> bool:
    """거주지가 제주인지 ('서귀포시 동홍동'처럼 '제주'가 없어도, '제주 외 지역'은 아님)."""
    return "제주 외" not in region and ("제주" in region or "서귀포" in region)


# 구조화한 필드로 이미 판정한 조건이 other_conditions 에 다시 적혀 오면 뺀다 (필드 → 문구)
_COVERED = (
    (
        lambda r: r.living_apart,
        re.compile(r"부모와\s*(?:별도|따로)|세대주|세대\s*분리|독립\s*세대"),
    ),
    (lambda r: r.homeless, re.compile(r"무주택")),
    (lambda r: r.public_rental != "any", re.compile(r"공공\s*임대|행복주택")),
    (lambda r: r.marital != "any", re.compile(r"신혼|기혼|혼인|자녀")),
    (lambda r: r.median_income_limit is not None, re.compile(r"중위\s*소득")),
    (lambda r: r.personal_income_limit is not None, re.compile(r"연\s*소득|총\s*급여")),
)


def remaining_conditions(req: PolicyRequirements) -> list[str]:
    """프로필로 판단할 수 없어 '확인 필요'로 남길 조건 (구조화 필드와 겹치는 문구는 뺀다)."""
    return [
        c
        for c in req.other_conditions
        if not any(covered(req) and pattern.search(c) for covered, pattern in _COVERED)
    ]


def _checks(
    req: PolicyRequirements, p: UserProfile, ratio: int | None
) -> Iterable[tuple[bool | None, str]]:
    """(충족 여부, 이유). True 충족 / False 미충족 / None 프로필로 알 수 없음."""
    if req.marital == "married_or_parent":
        status = p.marital_status
        if status is None:
            yield None, "신혼부부·자녀 양육 가구 대상인지 확인 필요"
        elif status != "기혼":
            yield False, f"신혼부부·기혼·자녀 양육 가구 대상 (현재 {status})"
    if req.living_apart and "본가" in p.housing_type:  # 직접 입력의 '본가'도 같다
        yield False, f"부모와 따로 사는 청년 대상 (현재 {p.housing_type})"
    if req.homeless and p.housing_type == "자가":
        yield False, "무주택자 대상 (현재 자가)"
    if req.public_rental != "any":
        rental = any(w in p.housing_type for w in PUBLIC_RENTAL_WORDS)
        if req.public_rental == "required" and not rental:
            yield False, f"공공임대주택 입주자 대상 (현재 {p.housing_type})"
        elif req.public_rental == "excluded" and rental:
            yield False, f"공공임대주택 입주자는 제외 (현재 {p.housing_type})"
    if req.employment != "any":
        yield _employment(req.employment, p.employment_type)
    if req.region:
        area = req.region.replace("제주특별자치도", "").strip()
        if area and area not in p.region:
            yield False, f"{area} 거주자 대상 (현재 {p.region})"
    if req.median_income_limit is not None:
        yield _median(req.median_income_limit, ratio)
    if req.personal_income_limit is not None:
        yield _personal(req.personal_income_limit, p.monthly_net_income * 12)


KNOWN_EMPLOYMENT = ("정규직", "계약직", "아르바이트", "프리랜서", "자영업", "학생", "대학생")
KNOWN_EMPLOYMENT += ("미취업", "구직 중", "무직")


def _employment(required: str, current: str) -> tuple[bool | None, str]:
    label = EMPLOYMENT_LABELS[required]
    if current not in KNOWN_EMPLOYMENT:  # 직접 입력 모드 등 고용 형태를 모름
        return None, f"{label} 대상인지 확인 필요"
    reason = f"{label} 대상 (현재 {current})"
    employed = current in ("정규직", "계약직", "아르바이트", "프리랜서")
    match required:
        case "employed":
            return employed or current == "자영업", reason
        case "regular":
            return current == "정규직", reason
        case "unemployed":
            return current in ("미취업", "구직 중", "무직"), reason
        case "student":
            return current in ("학생", "대학생"), reason
        case _:
            return current == "자영업", reason


# 직장 조건 (예: '고용보험 피보험자수 1인 이상 도내 중소기업 재직')
# 회사 규모·소재지·고용 형태로 판정한다
_SME = re.compile(r"중소\s*기업")
_IN_JEJU = re.compile(r"도내|제주")
_INSURANCE = re.compile(r"고용\s*보험")
# 기간·인원처럼 프로필로 알 수 없는 내용이 함께 있으면 충족으로 보지 않는다 (미충족만 판정)
_UNKNOWABLE = re.compile(
    r"\d+\s*(?:개월|년|일)|\d+\s*인\s*(?:미만|이하)|이상\s*근무|근속|매출|업종"
)
# 근로자는 고용보험 의무 가입이라, 회사에 다니는 정규직·계약직이면 피보험자가 1명 이상이다
INSURED_EMPLOYMENT = ("정규직", "계약직")
NOT_WORKING = ("미취업", "구직 중", "무직", "학생", "대학생")


def _employer(condition: str, p: UserProfile) -> tuple[bool | None, list[str]]:
    """직장 조건을 프로필로 판정한다. (True 충족 / False 미충족 / None 알 수 없음, 미충족 이유)."""
    sme, insurance = _SME.search(condition), _INSURANCE.search(condition)
    if not (sme or insurance):
        return None, []
    verdicts: list[bool | None] = []
    failed: list[str] = []
    if p.employment_type in NOT_WORKING:
        return False, [f"회사에 다니는 청년 대상 (현재 {p.employment_type})"]
    if sme:
        if p.company_size is None:
            verdicts.append(None)
        elif p.company_size != "중소기업":
            failed.append(f"중소기업 재직자 대상 (현재 {p.company_size})")
        else:
            verdicts.append(True)
        if _IN_JEJU.search(condition):
            if p.workplace_region is None:
                verdicts.append(None)
            elif not lives_in_jeju(p.workplace_region):
                failed.append(f"제주 소재 회사 재직자 대상 (현재 회사 {p.workplace_region})")
            else:
                verdicts.append(True)
    if insurance:
        verdicts.append(True if p.employment_type in INSURED_EMPLOYMENT else None)
    if failed:
        return False, failed
    if all(v is True for v in verdicts) and not _UNKNOWABLE.search(condition):
        return True, []
    return None, []


def _median(limit: int, ratio: int | None) -> tuple[bool | None, str]:
    if ratio is None:
        return None, f"가구 기준 중위소득 {limit}% 이하인지 확인 필요"
    label = f"가구 기준 중위소득 {limit}% 이하 (현재 약 {ratio}%)"
    if ratio > limit + INCOME_MARGIN:
        return False, label
    if ratio < limit - INCOME_MARGIN:
        return True, label
    return None, f"{label}: 기준과 가까워 확인 필요"


def _personal(limit: int, net_annual: int) -> tuple[bool | None, str]:
    label = f"본인 연 소득 {won(limit)} 이하"
    if net_annual > limit:
        return False, f"{label} (실수령 기준 약 {won(net_annual)})"
    if net_annual / NET_TO_GROSS <= limit:
        return True, label
    return None, f"{label}인지 확인 필요 (실수령 기준 약 {won(net_annual)})"
