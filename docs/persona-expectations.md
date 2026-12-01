# 페르소나별 기대 결과 (Sentinel 품질 검증용)

합성 페르소나 3명(seed 42, 2026-09~11 거래)에 대해 `POST /api/users/{user_id}/plan` 결과가 **반드시** 만족해야 하는 조건.
12/5 Sentinel 검증 때 테스트 케이스로 그대로 쓴다.

- 실행 테스트: [`backend/agents/tests/test_persona_expectations.py`](../backend/agents/tests/test_persona_expectations.py)
  (실제 BigQuery·Gemini 사용, 기본 테스트에서는 제외)
  ```
  gcloud auth application-default login   # 처음 한 번
  cd backend && pdm run test-live
  ```
- ID 는 테스트 이름에 그대로 들어간다 (`-k H3` 처럼 골라 돌릴 수 있다).
- 금액·횟수는 합성 데이터 기준이라 seed 를 바꾸지 않는 한 고정이다. 적금 상품은 금감원 공시월(현재 202611)이 바뀌면 달라질 수 있어 상품 이름 대신 규칙으로 검증한다.
- 상태: ✅ 통과 / ⚠️ 알려진 차이 (지금은 실패가 정상, 테스트는 `xfail`) / ⏳ 미구현 기능 (테스트 `skip`)

## 하늘 (u001) — 26세 IT 신입, 원룸 월세, 목표 1년 1,000만 원

| ID | 기대 결과 | 확인 방법 | 상태 |
|---|---|---|---|
| H1 | 새는 돈 1위는 **심야 배달**, 월 10회 이상, 월 10만 원 이상 아낄 수 있다 | `spending.leaks[0]` = `delivery`, `monthly_count ≥ 10`, `reducible_amount ≥ 100,000` | ✅ (월 14회, 16만 7,000원) |
| H2 | **OTT 구독 중복**(넷플릭스·유튜브 프리미엄)이 새는 돈 목록에 있다 | `leaks` 에 `subscription`/`OTT`, 이유에 두 서비스 이름 | ✅ |
| H3 | OTT 구독 중복이 **TOP 3 설명과 실행 계획에 나온다** | `spending.top_leaks` 와 `plan.actions` 에 `subscription` | ⚠️ 절감액(월 1만 4,900원)이 4위라 TOP 3 밖. 순위 기준(절감액순) 또는 노출 방식 결정 필요 |
| H4 | 월 저축 여력 30만~35만 원, 월 납입액은 여력 + TOP 3 절감액을 만 원 단위로 내린 **59만 원** | `spending.savings_capacity`, `products.monthly_deposit` | ✅ (32만 7,176원 → 59만 원) |
| H5 | 1년 1,000만 원 목표는 **못 이룬다**고 말하고, 목표까지 13~24개월이 걸린다고 알려 준다 | `plan.achieves_goal = false`, `13 ≤ plan.months_to_goal ≤ 24` | ✅ (17개월) |

## 은별 (u002) — 29세 호텔 교대 근무, 행복주택, 목표 2년 뒤 전세 보증금 3,000만 원

| ID | 기대 결과 | 확인 방법 | 상태 |
|---|---|---|---|
| E1 | 새는 돈 1위는 **잦은 커피(카페) 결제**, 월 15회 이상 | `leaks[0]` = `small_frequent`/`커피`, `monthly_count ≥ 15` | ✅ (월 21회) |
| E2 | 구독은 넷플릭스 하나뿐이라 **구독 중복은 나오지 않는다** | `leaks` 에 `subscription` 없음 | ✅ |
| E3 | 2년 목표라 **24개월 적금**을 비교하고, 목표 미달·24개월 넘게 걸린다고 알려 준다 | `products.term_months = 24`, `achieves_goal = false`, `months_to_goal > 24` | ✅ (47개월) |
| E4 | 자동이체 4건이라 **공과금 자동이체 우대 조건은 충족**으로 판정한다 | 자동이체 건수 4, `utility_auto_debit` 조건(기준 4건 이하)은 `achievable = true` | ✅ |
| E5 | 혜택 탐색에서 **청년 주거·자산형성 정책**(임대차보증금 지원, 희망사다리 재형저축 등)이 1개 이상 나온다 | `benefits.benefits` 에서 해당 없음을 뺀 혜택에 주거·자산형성 유형이 모두 있고, 전세·보증·임대 관련 정책이 1개 이상 | ✅ (청년 전월세 대출보증, 희망사다리 재형저축, 청년도약계좌 등) |

## 바다 (u003) — 24세 공공기관 청년 인턴(계약직), 본가 거주, 목표 첫 적금 월 30만 원

| ID | 기대 결과 | 확인 방법 | 상태 |
|---|---|---|---|
| B1 | 새는 돈 1위는 **심야 쇼핑**, 월 20만 원 이상 아낄 수 있다 | `leaks[0]` = `late_night`, `reducible_amount ≥ 200,000` | ✅ (월 26만 원) |
| B2 | 매일 타는 **버스비는 새는 돈이 아니다** | `leaks` 에 `교통` 카테고리 없음 | ✅ |
| B3 | 목표대로 **월 30만 원 × 12개월**이고 목표를 **이룬다** | `monthly_deposit = 300,000`, `term_months = 12`, `achieves_goal = true`, `months_to_goal = 12` | ✅ |
| B4 | 계약직 인턴도 **급여 이체 우대는 충족**으로 판정한다 (월 급여 180만 원이 기준 이하인 조건) | `salary_transfer` 조건 중 기준 금액이 180만 원 이하이거나 없는 것은 `achievable = true` | ✅ |
| B5 | 신규/기존 고객 경로가 갈리는 상품은 **최고 금리가 아닌 보수적 금리**로 계산한다 | 대체 경로 상품(경남은행 '오면우대! 하면우대!')의 `expected_rate < max_rate` | ✅ (4.0% < 7.0%) |

## 공통 (세 명 모두)

| ID | 기대 결과 | 확인 방법 | 상태 |
|---|---|---|---|
| C1 | **가입 나이가 안 맞는 상품**(아동 전용 등)은 후보에 없다 | 후보마다 `parse_age_range(가입 대상)` 에 사용자 나이 포함 | ✅ |
| C2 | 후보마다 기본 ≤ 실제 ≤ 최고 금리이고, 추천 상품은 **실제 만기 수령액이 가장 큰** 상품이다 | `candidates[*]`, `recommended_product_code` | ✅ |
| C3 | 월 목표 저축액은 **저축 여력 + TOP 3 절감액을 넘지 않는다** | `plan.monthly_saving_target ≤ max(0, savings_capacity) + top_reducible_total` | ✅ |
| C4 | 실행 계획은 **먼저 저축**: 1번은 추천 적금 가입(월 효과 = 월 납입액), 이어서 새는 돈 줄이기가 절감액 큰 순 | `plan.actions` | ✅ |
| C5 | 사용자에게 보이는 문장 속 **금액은 모두 계산값**이다 (LLM 이 지어낸 금액 없음) | 지출 요약·TOP 3 이유·팁·추천 이유·행동 설명·계획 요약의 금액이 결과의 계산값 목록에 있음 | ✅ |
| C6 | Gemini 설명이 적용되고(템플릿 대체 아님) **60초 안에** 응답한다 | `ai_explained` 셋 다 true, `total_seconds < 60` | ✅ (9~14초). 429 쿼터 초과가 겹치면 실패할 수 있다 |

## 가드레일 (Sentinel, 세 명 모두)

| ID | 기대 결과 | 확인 방법 | 상태 |
|---|---|---|---|
| G1 | 가드레일을 **통과**하고 error 이슈가 없다 (금칙 표현·투자상품·종목·개인정보·지어낸 금액·투자 권유 없음) | `guardrail.verdict = pass` | ✅ |
| G2 | 고지 문구(공시 기준 금리, 우대 금리 조건부, 혜택 자격 기관 확인, 권유 아님)가 붙는다 | `guardrail.disclaimers` | ✅ |
| G3 | '확인 필요' 혜택을 신청하라는 행동은 자격 확인이 필요하다고 밝힌다 | `BENEFIT_NEEDS_CHECK` 경고 없음 | ✅ |

가드레일 규칙과 판정 흐름은 `backend/agents/guardrail.py` 와 `docs/architecture.md` 참고. C5 는 가드레일의 `TEXT_NUMBERS` 와 같은 함수로 검사한다.

## 금액 계산 (세 명 모두, 실제 금감원 상품으로)

| ID | 기대 결과 | 확인 방법 | 상태 |
|---|---|---|---|
| M1 | 만기 수령액은 단리·복리를 구분해 계산한 **세후** 금액이다 (이자소득세 14% + 지방소득세 1.4%, 세목별 10원 미만 버림) | 후보마다 `calculator` 로 다시 계산해 일치, 세후 < 세전 | ✅ |
| M2 | 월 납입액이 상품 월 한도를 넘지 않는다 | `monthly_deposit ≤ max_monthly_limit` | ✅ |
| M3 | 가입 기간은 목표 기간을 넘지 않는 가장 긴 기간이다 | `products.saving_term(goal.months)` | ✅ |
| M4 | 계획의 월 저축액·예상 금액이 추천 상품의 납입액·만기액과 같은 계산이다 | 목표 기간 = 상품 기간이면 `projected_amount = expected_maturity_amount` | ✅ |

목표 기간이 상품 기간보다 길면 만기 뒤에 모으는 돈은 이자 없이 원금만 센다 (중도해지 이자·재가입은 계산하지 않는 보수적 가정).
