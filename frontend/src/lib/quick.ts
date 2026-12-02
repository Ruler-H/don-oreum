import type { QuickPlan, QuickPlanRequest, UserPlan } from '../api/types';

/** 지출 정보(거래 내역·항목별 지출)를 넣었는지: 넣으면 사람 결과와 같은 전체 흐름 */
export function hasSpending(request: QuickPlanRequest): boolean {
  return Boolean(request.transactions?.length || request.category_spending?.length);
}

/**
 * 지출 정보를 넣은 직접 입력 결과를 사람 결과(UserPlan) 모양으로 (같은 화면 부품을 쓰려고).
 * 필드를 옮겨 담기만 하고 숫자는 바꾸지 않는다. 지출 분석·계획이 없으면 null.
 */
export function asUserPlan(quick: QuickPlan): UserPlan | null {
  if (!quick.spending || !quick.plan || !quick.guardrail) return null;
  return {
    profile: quick.profile,
    goal: quick.goal,
    spending: quick.spending,
    benefits: quick.benefits,
    products: quick.products,
    plan: quick.plan,
    guardrail: quick.guardrail,
    revisions: quick.revisions,
    steps: quick.steps,
    tool_calls: quick.tool_calls,
    total_seconds: quick.total_seconds,
    degraded: quick.degraded,
    source: quick.source,
  };
}
