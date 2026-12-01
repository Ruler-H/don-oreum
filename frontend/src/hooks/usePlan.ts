import { streamPlan } from '../api/plan';
import type { Partials, ProgressEvent, ToolEvent, UserPlan } from '../api/types';
import { getSnapshot } from '../lib/snapshots';
import { canUseFallback, useStreamed } from './useStreamed';

export type PlanState =
  | { status: 'idle' }
  | { status: 'loading'; events: ProgressEvent[]; tools: ToolEvent[]; partials: Partials }
  | { status: 'success'; plan: UserPlan }
  | { status: 'error'; message: string };

/**
 * userId(또는 attempt)가 바뀌면 계획을 SSE 로 새로 불러온다.
 * 서버에 닿지 못하거나 서버가 실패하면 미리 받아 둔 스냅샷을 보여 준다.
 * demo 면 서버가 저장한 결과를 진행 과정과 함께 다시 재생한다 (데모 모드).
 */
export function usePlan(userId: string | null, attempt = 0, demo = false): PlanState {
  const state = useStreamed<UserPlan>(
    userId ? `${userId}:${attempt}:${demo ? 'demo' : 'live'}` : null,
    (options) => streamPlan(userId ?? '', { ...options, demo }),
    (error) => (userId && canUseFallback(error) ? getSnapshot(userId) : null),
  );
  return state.status === 'success' ? { status: 'success', plan: state.data } : state;
}
