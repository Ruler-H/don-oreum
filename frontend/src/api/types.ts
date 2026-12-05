// 백엔드 Pydantic 계약에서 생성한 타입의 별칭 (src/api/schema.d.ts 는 npm run api:types 로 만든다)
import type { components } from './schema';

type Schemas = components['schemas'];

export type UserPlan = Schemas['UserPlan'];
export type UserProfile = Schemas['UserProfile'];
export type SavingsGoal = Schemas['SavingsGoal'];
export type SpendingAnalysis = Schemas['SpendingAnalysis'];
export type Leak = Schemas['Leak'];
export type CategorySpending = Schemas['CategorySpending'];
export type BenefitSearchResult = Schemas['BenefitSearchResult'];
export type Benefit = Schemas['Benefit'];
export type ProductComparison = Schemas['ProductComparison'];
export type ProductCandidate = Schemas['ProductCandidate'];
export type PreferentialCondition = Schemas['PreferentialCondition'];
export type SavingsPlan = Schemas['SavingsPlan'];
export type HousingLoanOption = Schemas['HousingLoanOption'];
export type PlanAction = Schemas['PlanAction'];
export type StepTiming = Schemas['StepTiming'];
export type GuardrailResult = Schemas['GuardrailResult'];
export type GuardrailCheck = Schemas['GuardrailCheck'];
export type GuardrailIssue = Schemas['GuardrailIssue'];
export type LocalCurrencySaving = Schemas['LocalCurrencySaving'];
export type DepositBasis = Schemas['DepositBasis'];
export type PolicySavingsOption = Schemas['PolicySavingsOption'];
export type QuickPlan = Schemas['QuickPlan'];
export type QuickPlanRequest = Schemas['QuickPlanRequest'];
export type Statement = Schemas['Statement'];
export type IncomeTx = Schemas['IncomeTx'];
export type StatementTx = Schemas['StatementTx'];
export type SetAsideTx = Schemas['SetAsideTx'];
export type SavingCandidate = Schemas['SavingCandidate'];
export type PlanQuestion = Schemas['PlanQuestion'];
export type Decision = Schemas['Decision'];
export type StatementPreview = Schemas['StatementPreview'];
export type CategoryInput = Schemas['CategoryInput'];
export type FixedCostInput = Schemas['FixedCostInput'];
export type EnrolledSaving = Schemas['EnrolledSaving'];
export type WhatIfBase = Schemas['WhatIfBase'];
export type WhatIfRequest = Schemas['WhatIfRequest'];
export type WhatIfResult = Schemas['WhatIfResult'];
export type Handoff = Schemas['Handoff'];
export type CalendarEvent = Schemas['CalendarEvent'];
export type AmountMatch = Schemas['AmountMatch'];
export type TextCheckResult = Schemas['TextCheckResult'];
export type Agent = StepTiming['agent'];

/**
 * SSE `step` 이벤트 (backend agents/orchestrator.py ProgressEvent).
 * 스트림 이벤트는 OpenAPI 스키마에 나오지 않아 직접 맞춘다.
 */
export type ProgressEvent = {
  status: 'start' | 'done' | 'fallback' | 'error';
  agent: Agent;
  step: string;
  at: number;
  seconds: number | null;
};

/** SSE `tool` 이벤트: 에이전트가 MCP 도구를 부름 (backend agents/orchestrator.py ToolEvent) */
export type ToolEvent = {
  status: 'start' | 'done' | 'error';
  agent: Agent;
  tool: string;
  at: number;
  seconds: number | null;
};

/**
 * SSE `partial` 이벤트: 지출·혜택·적금 결과 하나가 먼저 끝남 (backend orchestrator.PartialResult).
 * 화면은 끝난 카드부터 보여 주고, 마지막 `result` 가 오면 그것으로 바꾼다.
 */
export type PartialResult =
  | { section: 'spending'; data: SpendingAnalysis }
  | { section: 'benefits'; data: BenefitSearchResult }
  | { section: 'products'; data: ProductComparison };

/** 지금까지 받은 중간 결과 */
export type Partials = {
  spending?: SpendingAnalysis;
  benefits?: BenefitSearchResult;
  products?: ProductComparison;
};
