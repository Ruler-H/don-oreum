import { useEffect, useState } from 'react';
import { ApiError } from '../api/client';
import { fetchPlan } from '../api/plan';
import type { UserPlan } from '../api/types';

export type PlanState =
  | { status: 'idle' }
  | { status: 'loading' }
  | { status: 'success'; plan: UserPlan }
  | { status: 'error'; message: string };

type Result = { key: string; plan?: UserPlan; error?: string };

/**
 * userId(또는 attempt)가 바뀌면 계획을 새로 불러온다. 이전 요청은 취소한다.
 * 로딩 여부는 "지금 요청의 결과가 아직 없음"으로 계산한다 (effect 안에서 상태를 바로 바꾸지 않는다).
 */
export function usePlan(userId: string | null, attempt = 0): PlanState {
  const key = userId ? `${userId}:${attempt}` : null;
  const [result, setResult] = useState<Result | null>(null);

  useEffect(() => {
    if (!key || !userId) return;
    const controller = new AbortController();
    fetchPlan(userId, controller.signal)
      .then((plan) => setResult({ key, plan }))
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setResult({ key, error: messageOf(error) });
      });
    return () => controller.abort();
  }, [key, userId]);

  if (!key) return { status: 'idle' };
  if (result?.key !== key) return { status: 'loading' };
  if (result.plan) return { status: 'success', plan: result.plan };
  return { status: 'error', message: result.error ?? '알 수 없는 오류가 생겼어요.' };
}

function messageOf(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 404) return '사용자를 찾을 수 없어요.';
    if (error.status >= 500) return '계획을 만드는 중 문제가 생겼어요. 잠시 뒤 다시 시도해 주세요.';
    return error.message;
  }
  return '서버에 연결하지 못했어요. 네트워크를 확인해 주세요.';
}
