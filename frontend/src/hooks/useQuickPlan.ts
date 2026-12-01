import { streamQuickPlan } from '../api/plan';
import type { QuickPlan, QuickPlanRequest } from '../api/types';
import { useStreamed, type StreamState } from './useStreamed';

/** 직접 입력 모드. request(또는 attempt)가 바뀌면 새로 불러온다. */
export function useQuickPlan(
  request: QuickPlanRequest | null,
  attempt = 0,
): StreamState<QuickPlan> {
  return useStreamed<QuickPlan>(
    request ? `${JSON.stringify(request)}:${attempt}` : null,
    (options) => streamQuickPlan(request!, options),
  );
}
