import { useEffect, useState } from 'react';
import { ApiError } from '../api/client';
import { streamPlan } from '../api/plan';
import type { ProgressEvent, ToolEvent, UserPlan } from '../api/types';
import { getSnapshot } from '../lib/snapshots';

export type PlanState =
  | { status: 'idle' }
  | { status: 'loading'; events: ProgressEvent[]; tools: ToolEvent[] }
  | { status: 'success'; plan: UserPlan }
  | { status: 'error'; message: string };

type Result = { key: string; plan?: UserPlan; error?: string };
type Progress = { key: string; events: ProgressEvent[]; tools: ToolEvent[] };

/**
 * userId(또는 attempt)가 바뀌면 계획을 SSE 로 새로 불러온다. 이전 요청은 취소한다.
 * 에이전트 진행 이벤트는 loading 상태의 events 로 쌓인다.
 * 로딩 여부는 "지금 요청의 결과가 아직 없음"으로 계산한다 (effect 안에서 상태를 바로 바꾸지 않는다).
 */
export function usePlan(userId: string | null, attempt = 0): PlanState {
  const key = userId ? `${userId}:${attempt}` : null;
  const [result, setResult] = useState<Result | null>(null);
  const [progress, setProgress] = useState<Progress | null>(null);

  useEffect(() => {
    if (!key || !userId) return;
    const controller = new AbortController();
    streamPlan(userId, {
      signal: controller.signal,
      onStep: (event) =>
        setProgress((prev) => {
          const base = prev?.key === key ? prev : { key, events: [], tools: [] };
          return { ...base, events: [...base.events, event] };
        }),
      onTool: (event) =>
        setProgress((prev) => {
          const base = prev?.key === key ? prev : { key, events: [], tools: [] };
          return { ...base, tools: [...base.tools, event] };
        }),
    })
      .then((plan) => setResult({ key, plan }))
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        // 서버에 닿지 못했거나 서버가 실패했으면 미리 받아 둔 스냅샷을 보여 준다 (404·422 는 그대로)
        const snapshot = canUseSnapshot(error) ? getSnapshot(userId) : null;
        setResult(snapshot ? { key, plan: snapshot } : { key, error: messageOf(error) });
      });
    return () => controller.abort();
  }, [key, userId]);

  if (!key) return { status: 'idle' };
  if (result?.key !== key) {
    const current = progress?.key === key ? progress : null;
    return { status: 'loading', events: current?.events ?? [], tools: current?.tools ?? [] };
  }
  if (result.plan) return { status: 'success', plan: result.plan };
  return { status: 'error', message: result.error ?? '알 수 없는 오류가 생겼어요.' };
}

function canUseSnapshot(error: unknown): boolean {
  return !(error instanceof ApiError) || error.status >= 500 || error.status === 408;
}

function messageOf(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 404) return '사용자를 찾을 수 없어요.';
    if (error.status >= 500) return '계획을 만드는 중 문제가 생겼어요. 잠시 뒤 다시 시도해 주세요.';
    return error.message;
  }
  return '서버에 연결하지 못했어요. 네트워크를 확인해 주세요.';
}
