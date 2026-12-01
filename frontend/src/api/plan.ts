import { request } from './client';
import type { UserPlan } from './types';

/** 이번 달 실행 계획 (지출 분석·혜택·적금·계획). 보통 10~20초 걸린다. */
export function fetchPlan(userId: string, signal?: AbortSignal): Promise<UserPlan> {
  return request<UserPlan>(`/api/users/${encodeURIComponent(userId)}/plan`, {
    method: 'POST',
    signal,
  });
}
