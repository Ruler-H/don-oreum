import { useEffect, useRef, useState } from 'react';
import { ApiError } from '../api/client';
import type { StreamOptions } from '../api/plan';
import type { Partials, ProgressEvent, ToolEvent } from '../api/types';

export type StreamState<T> =
  | { status: 'idle' }
  | { status: 'loading'; events: ProgressEvent[]; tools: ToolEvent[]; partials: Partials }
  | { status: 'success'; data: T }
  | { status: 'error'; message: string };

type Result<T> = { key: string; data?: T; error?: string };
type Progress = {
  key: string;
  events: ProgressEvent[];
  tools: ToolEvent[];
  partials: Partials;
};

/**
 * key 가 바뀌면 start 로 새로 불러온다 (이전 요청은 취소). 진행 이벤트와 먼저 끝난 중간 결과는
 * loading 상태에 쌓인다.
 * 실패하면 fallback(error) 이 돌려준 값을 결과로 쓰고, 없으면 오류 메시지.
 * 로딩 여부는 "지금 key 의 결과가 아직 없음"으로 계산한다 (effect 안에서 상태를 바로 바꾸지 않는다).
 */
export function useStreamed<T>(
  key: string | null,
  start: (options: StreamOptions) => Promise<T>,
  fallback?: (error: unknown) => T | null,
): StreamState<T> {
  const [result, setResult] = useState<Result<T> | null>(null);
  const [progress, setProgress] = useState<Progress | null>(null);
  // start·fallback 은 렌더마다 새 함수라 key 가 바뀔 때만 다시 부르도록 ref 로 둔다
  const startRef = useRef(start);
  const fallbackRef = useRef(fallback);
  useEffect(() => {
    startRef.current = start;
    fallbackRef.current = fallback;
  });

  useEffect(() => {
    if (!key) return;
    const controller = new AbortController();
    const add = (update: (p: Progress) => Progress) =>
      setProgress((prev) =>
        update(prev?.key === key ? prev : { key, events: [], tools: [], partials: {} }),
      );
    startRef
      .current({
        signal: controller.signal,
        onStep: (event) => add((p) => ({ ...p, events: [...p.events, event] })),
        onTool: (event) => add((p) => ({ ...p, tools: [...p.tools, event] })),
        onPartial: (event) =>
          add((p) => ({ ...p, partials: { ...p.partials, [event.section]: event.data } })),
      })
      .then((data) => setResult({ key, data }))
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        const substitute = fallbackRef.current?.(error) ?? null;
        setResult(substitute ? { key, data: substitute } : { key, error: messageOf(error) });
      });
    return () => controller.abort();
  }, [key]);

  if (!key) return { status: 'idle' };
  if (result?.key !== key) {
    const current = progress?.key === key ? progress : null;
    return {
      status: 'loading',
      events: current?.events ?? [],
      tools: current?.tools ?? [],
      partials: current?.partials ?? {},
    };
  }
  if (result.data !== undefined) return { status: 'success', data: result.data };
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

/** 서버에 닿지 못했거나 서버가 실패했을 때만 대체 결과를 쓴다 (404·422 는 그대로 오류) */
export function canUseFallback(error: unknown): boolean {
  return !(error instanceof ApiError) || error.status >= 500 || error.status === 408;
}
