"""직접 입력 모드: 지출 정보가 없어도 페르소나와 같은 전체 흐름 (저축 여력은 가정)."""

import asyncio

import pytest
from django.urls import reverse

from agents import quick
from agents.quick import QuickPlanRequest
from agents.tests.test_orchestrator import (  # noqa: F401 (pytest 픽스처)
    _clear_cache,
    mocked,
    parse_sse,
)

REQ = QuickPlanRequest(
    age=27, region="서귀포시", monthly_income=2_400_000, goal_amount=6_000_000, goal_months=12
)


def test_지출_정보가_없어도_페르소나와_같은_전체_흐름(mocked):  # noqa: F811
    events, tools = [], []

    result = asyncio.run(quick.run_quick(REQ, on_event=events.append, on_tool=tools.append))

    assert {s.agent for s in result.steps} >= {
        "spending",
        "benefits",
        "products",
        "planner",
        "guardrail",
    }
    assert result.spending_source == "none"
    assert result.spending and result.plan and result.guardrail
    assert result.plan.actions  # 이번 달 할 일까지
    # 질문 칩도 페르소나와 같이 (지출 정보가 없으면 새는 돈은 찾지 않았다고 답한다)
    leaks = next(q for q in result.questions if q.question_id == "leaks")
    assert leaks.answer[0] == "지출 정보가 없어 새는 돈은 찾지 않았어요."
    # 저축 여력은 소득의 절반으로 가정하고, 분석 문장도 가정이라고 쓴다
    assert result.spending.savings_capacity == 1_200_000
    assert result.spending.capacity_assumption == "월 소득의 절반 (가정)"
    assert result.spending.summary.startswith(
        "지출 정보가 없어 월 소득 240만 원의 절반인 120만 원을 저축 여력으로 가정했어요."
    )
    assert [c.category for c in result.spending.category_breakdown] == ["생활비 (가정)"]
    assert result.spending.leaks == [] and result.spending.local_currency is None
    for name in ("get_user_profile", "get_monthly_spending", "find_leaks"):
        mocked[name].assert_not_called()  # 거래 내역 도구는 안 쓴다
    assert {e["agent"] for e in tools} == {"benefits", "products"}
    assert result.profile.region == "제주특별자치도 서귀포시"
    assert result.benefits.benefits
    assert any(a.startswith("지출 정보가 없어 월 소득의 절반을") for a in result.assumptions)


def test_월_납입액은_목표를_기간으로_나누되_소득의_절반까지(mocked):  # noqa: F811
    result = asyncio.run(quick.run_quick(REQ))
    capped = asyncio.run(
        quick.run_quick(REQ.model_copy(update={"monthly_income": 600_000}), use_cache=False)
    )

    assert result.monthly_deposit == 500_000  # 600만 원 ÷ 12개월
    assert capped.monthly_deposit == 300_000  # 소득 60만 원의 절반
    mocked["search_savings"].assert_any_call(12, 300_000, age=27, limit=50)


def test_거래_내역이_없으면_카드_실적_우대는_확인_필요(mocked):  # noqa: F811
    result = asyncio.run(quick.run_quick(REQ))

    [pick] = [
        c
        for c in result.products.candidates
        if c.product_code == result.products.recommended_product_code
    ]
    card = [p for p in pick.preferential_conditions if p.condition_type == "card_usage"]
    assert card and all(p.achievable is None for p in card)
    assert "확인 필요" in card[0].note
    assert pick.expected_rate < pick.max_rate


def test_추천_이유에_금칙어가_있으면_계산값만_쓴_문장으로(mocked):  # noqa: F811
    from unittest.mock import patch

    from agents.products import ProductPitch

    bad = ProductPitch(
        pitch="{bank} {product}는 무조건 수익 보장이에요. "
        "{deposit} {term} {maturity} {expected_rate}"
    )
    with patch("agents.products.generate_json", return_value=bad):
        result = asyncio.run(quick.run_quick(REQ))

    assert "무조건" not in result.products.recommendation_reason
    assert result.products.recommendation_reason.endswith("받아요.")


def test_같은_입력은_캐시(mocked):  # noqa: F811
    asyncio.run(quick.run_quick(REQ))
    second = asyncio.run(quick.run_quick(REQ))

    assert second.source == "cache"
    assert mocked["search_savings"].call_count == 1


@pytest.mark.django_db
def test_POST_quick_plan(client, mocked):  # noqa: F811
    response = client.post(
        reverse("api-1.0.0:quick-plan"), REQ.model_dump(), content_type="application/json"
    )

    assert response.status_code == 200
    assert response.json()["monthly_deposit"] == 500_000
    assert response.json()["plan"]["actions"]


@pytest.mark.django_db
@pytest.mark.parametrize(
    "bad", [{"age": 45}, {"region": "서울"}, {"goal_months": 0}, {"monthly_income": -1}]
)
def test_POST_quick_plan_입력_검증은_422(client, mocked, bad):  # noqa: F811
    body = REQ.model_dump() | bad

    response = client.post(reverse("api-1.0.0:quick-plan"), body, content_type="application/json")

    assert response.status_code == 422


def test_SSE_quick_plan(client, mocked):  # noqa: F811
    response = client.post(
        reverse("api-1.0.0:quick-plan-stream"),
        REQ.model_dump_json(exclude_none=True),
        content_type="application/json",
    )

    events = parse_sse(response.streaming_content)
    assert events[-1][0] == "result"
    assert events[-1][1]["monthly_deposit"] == 500_000
    assert {kind for kind, _ in events[:-1]} == {"step", "tool", "partial"}


def test_주거_혼인_가구원_수가_혜택_판정에_쓰인다(mocked):  # noqa: F811
    from unittest.mock import patch

    from agents import policy_rules
    from agents.schemas import BenefitType

    # 신혼부부 대상 정책: 기혼이면 혼인 조건 충족, 남은 조건만 확인 필요
    married_only = policy_rules._Batch(
        policies=[
            policy_rules._Extracted(
                policy_no=1,
                benefit_type=BenefitType.HOUSING,
                marital="married_or_parent",
                other_conditions=["무주택 세대"],
            )
        ]
    )
    req = REQ.model_copy(update={"housing": "전세", "marital_status": "기혼", "household_size": 3})
    with patch.object(policy_rules, "generate_json", return_value=married_only):
        result = asyncio.run(quick.run_quick(req, use_cache=False))

    [benefit] = [b for b in result.benefits.benefits if b.benefit_id == "p1"]
    assert benefit.unmet_conditions == ["무주택 세대 확인 필요"]
    assert (result.profile.housing_type, result.profile.household_size) == ("전세", 3)


def test_고용_형태와_회사_규모_소재지를_넣으면_프로필에_담는다():
    worker = REQ.model_copy(
        update={
            "employment_type": "정규직",
            "company_size": "중소기업",
            "workplace_region": "서귀포시",
        }
    )
    profile = quick.profile_of(worker)
    assert (profile.employment_type, profile.company_size, profile.workplace_region) == (
        "정규직",
        "중소기업",
        "서귀포시",
    )
    # 회사에 다니지 않으면 골라 둔 회사 정보는 쓰지 않는다
    student = quick.profile_of(worker.model_copy(update={"employment_type": "학생"}))
    assert (student.company_size, student.workplace_region) == (None, None)
    # 입력하지 않으면 예전처럼 '입력 안 함'
    assert quick.profile_of(REQ).employment_type == quick.NOT_GIVEN


# ---------------------------------------------------------------------------
# 지출 정보를 주면 페르소나와 같은 전체 흐름 (지출 분석·계획·가드레일)
# ---------------------------------------------------------------------------


def _statement_txs():
    from datetime import datetime, timedelta

    from agents.schemas import StatementTx

    start = datetime(2026, 9, 1)
    txs = []
    for d in range(30):
        day = start + timedelta(days=d)
        if d % 7 in (1, 4):  # 심야 배달 주 2번
            txs.append(("배달의민족", 24_000, "식비", "배달", day.replace(hour=23)))
        txs.append(("동네 식당", 9_000, "식비", "외식", day.replace(hour=12)))
    txs.append(("노형동 원룸 임대인", 450_000, "주거", "월세", start.replace(hour=8)))
    txs.append(("노형 주유소", 60_000, "교통", "유류비", start.replace(hour=9)))
    return [
        StatementTx(
            tx_id=f"s{i:04d}",
            tx_at=at,
            amount=amount,
            merchant=merchant,
            category=cat,
            subcategory=sub,
            payment_method="신용카드",
        )
        for i, (merchant, amount, cat, sub, at) in enumerate(txs, start=1)
    ]


WITH_STATEMENT = REQ.model_copy(update={"transactions": _statement_txs(), "region": "제주시"})


def test_거래_내역을_주면_지출_분석과_계획까지_만들고_데이터_도구는_안_쓴다(mocked):  # noqa: F811
    events, partials = [], []

    result = asyncio.run(
        quick.run_quick(WITH_STATEMENT, on_event=events.append, on_partial=partials.append)
    )

    assert result.spending_source == "statement"
    assert result.spending is not None and result.plan is not None and result.guardrail
    assert {s.agent for s in result.steps} >= {
        "data",
        "spending",
        "benefits",
        "products",
        "planner",
        "guardrail",
    }
    assert events[0]["step"] == "지출 정리"
    assert {p["section"] for p in partials} == {"spending", "benefits", "products"}
    # 소득은 입력값, 지출은 올린 내역
    assert result.spending.monthly_income == 2_400_000
    assert result.spending.transactions_known
    assert result.spending.leaks[0].title == "심야 배달"
    # 월세·자가용은 거래 내역에서 (월세 450,000 ÷ 1개월, 유류비 거래가 있음)
    assert result.profile.monthly_rent == 450_000
    assert result.profile.has_car
    assert result.spending.local_currency is not None  # 동네 식당 → 탐나는전
    for name in ("get_user_profile", "get_monthly_spending", "find_leaks"):
        mocked[name].assert_not_called()  # BigQuery 거래 도구는 쓰지 않는다
    assert any("저장하지 않아요" in a for a in result.assumptions)


def test_거래_내역이_든_결과는_캐시하지_않는다(mocked):  # noqa: F811
    asyncio.run(quick.run_quick(WITH_STATEMENT))
    second = asyncio.run(quick.run_quick(WITH_STATEMENT))

    assert second.source == "live"
    assert mocked["search_savings"].call_count == 2


def test_항목별_지출을_주면_새는_돈_없이_계획까지(mocked):  # noqa: F811
    from agents.schemas import CategoryInput

    req = REQ.model_copy(
        update={
            "category_spending": [
                CategoryInput(category="주거", monthly_amount=500_000),
                CategoryInput(category="식비", monthly_amount=400_000),
            ]
        }
    )

    result = asyncio.run(quick.run_quick(req))

    assert result.spending_source == "categories"
    assert result.spending.savings_capacity == 1_500_000
    assert result.spending.leaks == []
    assert not result.spending.transactions_known
    assert result.plan is not None
    assert any("새는 돈 찾기는 하지 않았" in a for a in result.assumptions)


def test_거래_내역과_항목별_지출은_함께_보낼_수_없다():
    from agents.schemas import CategoryInput

    with pytest.raises(ValueError, match="하나만"):
        QuickPlanRequest(
            **REQ.model_dump(exclude={"transactions", "category_spending"}),
            transactions=_statement_txs(),
            category_spending=[CategoryInput(category="식비", monthly_amount=1)],
        )


@pytest.mark.django_db
def test_SSE_거래_내역을_보내면_partial_과_계획이_온다(client, mocked):  # noqa: F811
    response = client.post(
        reverse("api-1.0.0:quick-plan-stream"),
        WITH_STATEMENT.model_dump_json(exclude_none=True),
        content_type="application/json",
    )

    events = parse_sse(response.streaming_content)
    kind, data = events[-1]
    assert kind == "result"
    assert data["spending_source"] == "statement"
    assert data["plan"]["actions"]
    assert "partial" in {k for k, _ in events}


@pytest.mark.django_db
def test_거래_기간이_짧으면_스트림을_열기_전에_422(client, mocked):  # noqa: F811
    short = [t for t in _statement_txs() if t.tx_at.day <= 10]
    body = REQ.model_copy(update={"transactions": short}).model_dump_json(exclude_none=True)

    response = client.post(
        reverse("api-1.0.0:quick-plan-stream"), body, content_type="application/json"
    )

    assert response.status_code == 422
    assert "한 달" in response.json()["detail"]


@pytest.mark.django_db
def test_POST_statements_파일을_읽어_분류한다(client):
    from django.core.files.uploadedfile import SimpleUploadedFile

    from agents.tests.test_statement import card_csv, month_of_card

    upload = SimpleUploadedFile("card.csv", card_csv(month_of_card()), content_type="text/csv")
    with patch_llm_off():
        response = client.post(reverse("api-1.0.0:statements"), {"files": [upload]})

    assert response.status_code == 200
    body = response.json()
    assert body["files"] == ["card.csv"]
    assert body["months"] == 1
    assert body["transactions"][0]["category"] == "카페"
    assert body["monthly_spending"] > 0


@pytest.mark.django_db
def test_POST_statements_읽을_수_없는_파일은_422(client):
    from django.core.files.uploadedfile import SimpleUploadedFile

    upload = SimpleUploadedFile("card.pdf", b"x")
    response = client.post(reverse("api-1.0.0:statements"), {"files": [upload]})

    assert response.status_code == 422
    assert "card.pdf" in response.json()["detail"]


def patch_llm_off():
    from unittest.mock import patch

    from agents.llm import LLMError

    return patch("agents.categorize.generate_json", side_effect=LLMError("테스트"))


def test_지출이_소득보다_크고_새는_돈이_없어도_가드레일을_통과한다(mocked):  # noqa: F811
    """'…원이 모자라요' 의 금액(저축 여력의 절댓값)도 계산값이다 (예전엔 block)."""
    from agents.schemas import CategoryInput

    req = REQ.model_copy(
        update={"category_spending": [CategoryInput(category="주거", monthly_amount=3_000_000)]}
    )

    result = asyncio.run(quick.run_quick(req))

    assert result.spending.savings_capacity == -600_000
    assert result.spending.summary.endswith("60만 원이 모자라요.")
    assert result.guardrail.verdict == "pass"
    assert not [i for i in result.guardrail.issues if i.rule_id == "TEXT_NUMBERS"]


@pytest.mark.django_db
def test_POST_statements_preview(client):
    body = {"transactions": [t.model_dump(mode="json") for t in _statement_txs()]}

    response = client.post(
        reverse("api-1.0.0:statements-preview"), body, content_type="application/json"
    )

    assert response.status_code == 200
    assert response.json()["months"] == 1
    assert response.json()["monthly_spending"] > 0


@pytest.mark.django_db
def test_POST_statements_preview_기간이_짧으면_422(client):
    short = [t.model_dump(mode="json") for t in _statement_txs() if t.tx_at.day <= 5]

    response = client.post(
        reverse("api-1.0.0:statements-preview"),
        {"transactions": short},
        content_type="application/json",
    )

    assert response.status_code == 422


# ---------------------------------------------------------------------------
# 이미 가입한 정책 적금
# ---------------------------------------------------------------------------


def _with_future_savings(mocked):  # noqa: F811
    from agents.tests.test_orchestrator import POLICY

    core = POLICY.model_copy(
        update={"policy_id": "20260605005400113228", "name": "청년미래적금", "distance": 0.0}
    )
    mocked["get_policies"].return_value = [core]


def test_이미_가입한_정책_적금은_해당_없음_가입_중으로_다시_추천하지_않는다(mocked):  # noqa: F811
    from agents.schemas import EnrolledSaving

    _with_future_savings(mocked)
    req = WITH_STATEMENT.model_copy(
        update={"enrolled_savings": [EnrolledSaving(name="청년미래적금", monthly_amount=500_000)]}
    )

    result = asyncio.run(quick.run_quick(req))

    [future] = [b for b in result.benefits.benefits if b.name == "청년미래적금"]
    assert future.eligibility == "ineligible"
    assert future.unmet_conditions == ["이미 가입해 넣고 있어요"]
    assert result.products.policy_option is None  # 요약 카드의 비교도 없다
    assert not [a for a in result.plan.actions if "청년미래적금" in a.title]
    assert result.profile.enrolled_savings == ["청년미래적금"]
    assert any("다시 추천하지 않았어요" in a for a in result.assumptions)


def test_가입한_적금_납입액은_저축_여력에서_뺀다(mocked):  # noqa: F811
    from agents.schemas import EnrolledSaving

    before = asyncio.run(quick.run_quick(WITH_STATEMENT))
    req = WITH_STATEMENT.model_copy(
        update={"enrolled_savings": [EnrolledSaving(name="청년미래적금", monthly_amount=500_000)]}
    )
    after = asyncio.run(quick.run_quick(req))

    assert after.spending.savings_capacity == before.spending.savings_capacity - 500_000
    assert "가입 중인 적금" in [c.category for c in after.spending.category_breakdown]
    assert any("적금·저축 월 50만 원은 매달 나가는 돈" in a for a in after.assumptions)


def test_지출_정보가_없으면_소득_절반에서_가입한_적금_납입액을_뺀다(mocked):  # noqa: F811
    from agents.schemas import EnrolledSaving

    req = REQ.model_copy(
        update={"enrolled_savings": [EnrolledSaving(name="청년미래적금", monthly_amount=500_000)]}
    )

    assert quick.assumed_summary(req).savings_capacity == 700_000  # 240만 원 절반 120만 - 50만


def test_그_밖의_적금도_정책_적금과_합쳐_저축_여력에서_뺀다(mocked):  # noqa: F811
    from agents.schemas import EnrolledSaving

    req = REQ.model_copy(
        update={
            "enrolled_savings": [EnrolledSaving(name="청년미래적금", monthly_amount=500_000)],
            "other_savings_monthly": 300_000,
        }
    )

    assert req.committed == 800_000
    assert quick.assumed_summary(req).savings_capacity == 400_000  # 120만 - 80만
    assert quick.enrolled_notes(req)[-1].startswith("이미 넣고 있는 적금·저축 월 80만 원")


def test_적금_금액_근거는_항목별_입력이면_저축_여력_지출_정보가_없을_때만_소득_절반_가정(mocked):  # noqa: F811
    from agents.schemas import CategoryInput, EnrolledSaving

    by_category = REQ.model_copy(
        update={"category_spending": [CategoryInput(category="주거", monthly_amount=1_650_000)]}
    )
    with_savings = REQ.model_copy(
        update={"enrolled_savings": [EnrolledSaving(name="청년미래적금", monthly_amount=200_000)]}
    )

    full = asyncio.run(quick.run_quick(by_category)).products.deposit_basis
    none = asyncio.run(quick.run_quick(REQ)).products.deposit_basis
    committed = asyncio.run(quick.run_quick(with_savings)).products.deposit_basis

    # 소득 240만 - 지출 165만 = 75만 (소득의 절반 120만이 아니다)
    assert (full.capacity_label, full.savings_capacity) == ("저축 여력", 750_000)
    assert (none.capacity_label, none.savings_capacity) == ("월 소득의 절반 (가정)", 1_200_000)
    assert committed.capacity_label == "월 소득의 절반에서 넣고 있는 적금을 뺀 금액 (가정)"
    assert committed.savings_capacity == 1_000_000


def test_항목별_입력으로_목표가_모자라면_줄일_곳과_탐나는전까지_계획에_넣는다(mocked):  # noqa: F811
    from agents.schemas import CategoryInput

    # 소득 250만 - 지출 180만 = 여력 70만. 1,000만 원 12개월 → 매달 84만 필요 (14만 모자람)
    req = REQ.model_copy(
        update={
            "region": "제주시",
            "monthly_income": 2_500_000,
            "goal_amount": 10_000_000,
            "category_spending": [
                CategoryInput(category="주거", monthly_amount=800_000),
                CategoryInput(category="식비", monthly_amount=500_000),
                CategoryInput(category="카페", monthly_amount=100_000),
                CategoryInput(category="쇼핑", monthly_amount=400_000),
            ],
        }
    )

    result = asyncio.run(quick.run_quick(req))

    cuts = {leak.title: leak.reducible_amount for leak in result.spending.leaks}
    assert sum(cuts.values()) >= 140_000 and set(cuts) <= {"식비", "카페", "쇼핑"}
    assert result.products.deposit_basis.deposit == 840_000  # 줄인 만큼 목표 금액을 넣는다
    titles = [a.title for a in result.plan.actions]
    assert any(t.endswith("줄이기") for t in titles)
    local = result.spending.local_currency
    # 탐나는전은 줄인 뒤 식비·카페 기준 (식비 50만 + 카페 10만 - 둘에서 줄이자고 한 금액)
    food_cafe_cuts = cuts.get("식비", 0) + cuts.get("카페", 0)
    assert food_cafe_cuts > 0
    assert local is not None and local.estimated
    assert local.eligible_monthly_spending == 600_000 - food_cafe_cuts
    assert any(a.action_type == "use_local_currency" for a in result.plan.actions)
    assert result.guardrail.verdict == "pass"
    assert any("20% 안에서 제안" in a for a in result.assumptions)
    assert any("최대치" in a for a in result.assumptions)


def test_제주_밖이면_탐나는전_추정을_하지_않는다(mocked):  # noqa: F811
    from agents.schemas import CategoryInput

    req = REQ.model_copy(
        update={
            "region": "제주 외 지역",
            "category_spending": [CategoryInput(category="식비", monthly_amount=400_000)],
        }
    )

    assert asyncio.run(quick.run_quick(req)).spending.local_currency is None


def test_카드_내역에_없는_계좌이체_고정비를_넣으면_지출에_더하고_월세로도_쓴다(mocked):  # noqa: F811
    from agents.schemas import FixedCostInput

    card_only = [t for t in _statement_txs() if t.subcategory != "월세"]
    base = WITH_STATEMENT.model_copy(update={"transactions": card_only})
    req = base.model_copy(
        update={
            "fixed_costs": [
                FixedCostInput(category="주거", monthly_amount=450_000),
                FixedCostInput(category="보험", monthly_amount=80_000),
            ]
        }
    )

    before = asyncio.run(quick.run_quick(base))
    after = asyncio.run(quick.run_quick(req))

    assert after.spending.monthly_spending == before.spending.monthly_spending + 530_000
    assert after.spending.savings_capacity == before.spending.savings_capacity - 530_000
    by_category = {c.category: c.monthly_amount for c in after.spending.category_breakdown}
    assert (by_category["주거"], by_category["보험"]) == (450_000, 80_000)
    # 카드 내역에 월세가 없으면 직접 넣은 월세·관리비를 월세 금액으로 (혜택 판정)
    assert (before.profile.monthly_rent, after.profile.monthly_rent) == (0, 450_000)
    assert any(
        "계좌이체 고정비 월 53만 원(월세·관리비 45만 원 · 보험 8만 원, 직접 입력)" in a
        for a in after.assumptions
    )


def test_고정비는_거래_내역과_함께만_항목은_한_번씩():
    import pydantic

    from agents.schemas import FixedCostInput

    rent = FixedCostInput(category="주거", monthly_amount=450_000)
    with pytest.raises(pydantic.ValidationError, match="거래 내역 파일과 함께만"):
        QuickPlanRequest.model_validate({**REQ.model_dump(), "fixed_costs": [rent.model_dump()]})
    with pytest.raises(pydantic.ValidationError, match="겹칩니다"):
        WITH_STATEMENT.model_validate(
            {**WITH_STATEMENT.model_dump(), "fixed_costs": [rent.model_dump(), rent.model_dump()]}
        )
