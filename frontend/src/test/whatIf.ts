import type { WhatIfBase, WhatIfResult } from '../api/types';

// 하늘: 저축 여력 32만, 새는 돈 TOP 3 월 57만 중 계획은 27만 원(47%), 적금 59만 원 → 17개월
export const WHAT_IF_BASE: WhatIfBase = {
  goal_amount: 10_000_000,
  deadline_months: 12,
  savings_capacity: 320_000,
  leak_total: 573_534,
  planned_cut: 271_000,
  planned_cut_percent: 47,
  planned_deposit: 590_000,
  planned_max_deposit: 590_000,
  rate: 5,
  rate_type: '단리',
  term_months: 12,
  monthly_limit: null,
  loan: null,
};

export function whatIfResult(overrides: Partial<WhatIfResult> = {}): WhatIfResult {
  return {
    cut_percent: 100,
    cut_amount: 573_534,
    max_deposit: 890_000,
    monthly_deposit: 890_000,
    loan_ratio: null,
    loan_amount: 0,
    target_amount: 10_000_000,
    months: 12,
    deadline_months: 12,
    within: true,
    projected_amount: 10_900_000,
    ...overrides,
  };
}
