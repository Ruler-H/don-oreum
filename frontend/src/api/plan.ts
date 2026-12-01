import { ApiError, BASE_URL, errorMessage, request, TIMEOUT_MESSAGE } from './client';
import { readSse } from './sse';
import type { ProgressEvent, ToolEvent, UserPlan } from './types';

/** 이번 달 실행 계획 (지출 분석·혜택·적금·계획). 진행 상황 없이 결과만. */
export function fetchPlan(userId: string, signal?: AbortSignal): Promise<UserPlan> {
  return request<UserPlan>(`/api/users/${encodeURIComponent(userId)}/plan`, {
    method: 'POST',
    signal,
  });
}

/** 시연용 스냅샷 (서버에 미리 저장한 정상 결과). 없으면 ApiError(404). */
export function fetchSnapshot(userId: string, signal?: AbortSignal): Promise<UserPlan> {
  return request<UserPlan>(`/api/users/${encodeURIComponent(userId)}/plan/snapshot`, { signal });
}

// 진행 상황을 보여 주므로 한 번에 받는 요청(60초)보다 넉넉히 기다린다
export const STREAM_TIMEOUT_MS = 120_000;

type StreamOptions = {
  signal?: AbortSignal;
  onStep?: (event: ProgressEvent) => void;
  onTool?: (event: ToolEvent) => void;
};

/**
 * 실행 계획을 SSE 로 받는다. 에이전트가 시작·끝날 때마다 onStep, MCP 도구를 부를 때마다 onTool 을
 * 부르고, 결과를 돌려준다.
 * 서버가 보낸 error 이벤트는 ApiError(status) 로 바꾼다.
 */
export async function streamPlan(userId: string, options: StreamOptions = {}): Promise<UserPlan> {
  const { signal, onStep, onTool } = options;
  const timeout = AbortSignal.timeout(STREAM_TIMEOUT_MS);
  const combined = signal ? AbortSignal.any([signal, timeout]) : timeout;

  try {
    const response = await fetch(
      `${BASE_URL}/api/users/${encodeURIComponent(userId)}/plan/stream`,
      { headers: { Accept: 'text/event-stream' }, signal: combined },
    );
    if (!response.ok) throw new ApiError(response.status, await errorMessage(response));
    if (!response.body) throw new ApiError(502, '진행 상황을 받지 못했어요.');

    for await (const { event, data } of readSse(response.body)) {
      if (event === 'step') onStep?.(data as ProgressEvent);
      else if (event === 'tool') onTool?.(data as ToolEvent);
      else if (event === 'result') return data as UserPlan;
      else if (event === 'error') {
        const { status, message } = data as { status: number; message: string };
        throw new ApiError(status, message);
      }
    }
  } catch (error) {
    if (timeout.aborted) throw new ApiError(408, TIMEOUT_MESSAGE);
    throw error;
  }
  throw new ApiError(502, '결과를 받기 전에 연결이 끊겼어요.');
}
