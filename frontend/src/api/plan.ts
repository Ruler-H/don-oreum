import { ApiError, BASE_URL, errorMessage, request, TIMEOUT_MESSAGE } from './client';
import { readSse } from './sse';
import type {
  PartialResult,
  ProgressEvent,
  QuickPlan,
  QuickPlanRequest,
  Statement,
  StatementPreview,
  StatementTx,
  ToolEvent,
  UserPlan,
  TextCheckResult,
  WhatIfRequest,
  WhatIfResult,
} from './types';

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

/** '만약에' 시뮬레이터: 슬라이더 값으로 목표까지 걸리는 기간을 다시 계산 (LLM 없음, 빠름) */
export function simulateWhatIf(body: WhatIfRequest, signal?: AbortSignal): Promise<WhatIfResult> {
  return request<WhatIfResult>('/api/what-if', {
    method: 'POST',
    body,
    signal,
    timeoutMs: WHAT_IF_TIMEOUT_MS,
  });
}

export const WHAT_IF_TIMEOUT_MS = 10_000;

/** 가드레일 체험: 넣은 문장을 문장 규칙(오인 표현·투자상품·개인정보)으로 검사 (LLM 없음) */
export function checkGuardrailText(text: string, signal?: AbortSignal): Promise<TextCheckResult> {
  return request<TextCheckResult>('/api/guardrail/check-text', {
    method: 'POST',
    body: { text },
    signal,
    timeoutMs: WHAT_IF_TIMEOUT_MS,
  });
}

// 진행 상황을 보여 주므로 한 번에 받는 요청(60초)보다 넉넉히 기다린다
export const STREAM_TIMEOUT_MS = 120_000;

export type StreamOptions = {
  signal?: AbortSignal;
  onStep?: (event: ProgressEvent) => void;
  onTool?: (event: ToolEvent) => void;
  /** 지출·혜택·적금 결과가 하나 끝날 때마다 (실행 계획 스트림만 보낸다) */
  onPartial?: (event: PartialResult) => void;
};

/**
 * 실행 계획을 SSE 로 받는다. 에이전트가 시작·끝날 때마다 onStep, MCP 도구를 부를 때마다 onTool 을
 * 부르고, 결과를 돌려준다.
 */
export function streamPlan(
  userId: string,
  options: StreamOptions & { demo?: boolean } = {},
): Promise<UserPlan> {
  const query = options.demo ? '?demo=true' : '';
  return streamResult<UserPlan>(
    `/api/users/${encodeURIComponent(userId)}/plan/stream${query}`,
    options,
  );
}

/**
 * 직접 입력 모드 (나이·지역·월 소득·목표로 혜택 탐색 + 적금 추천).
 * 거래 내역(transactions)이나 항목별 지출(category_spending)을 넣으면 지출 분석·계획까지.
 * 거래 내역이 본문에 들어가 POST 로 보낸다.
 */
export function streamQuickPlan(
  request: QuickPlanRequest,
  options: StreamOptions = {},
): Promise<QuickPlan> {
  // 입력하지 않은 선택 항목(null)은 보내지 않는다
  const body = Object.fromEntries(
    Object.entries(request).filter(([, v]) => v !== null && v !== undefined),
  );
  return streamResult<QuickPlan>('/api/quick-plan/stream', options, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
}

/** 고른 지출 거래로 월평균을 다시 계산한다 (빼 둔 큰 출금을 넣거나 뺄 때). 기간은 올린 파일 전체 */
export function previewStatement(
  transactions: StatementTx[],
  period: Pick<Statement, 'period_start' | 'period_end'>,
  signal?: AbortSignal,
): Promise<StatementPreview> {
  return request<StatementPreview>('/api/statements/preview', {
    method: 'POST',
    body: { transactions, period_start: period.period_start, period_end: period.period_end },
    signal,
  });
}

/** 카드사·은행에서 내려받은 거래 내역 파일(.xlsx·CSV, 3개까지)을 읽어 분류한다. 서버에 저장하지 않는다 */
export function uploadStatements(files: File[], signal?: AbortSignal): Promise<Statement> {
  const form = new FormData();
  for (const file of files) form.append('files', file);
  return request<Statement>('/api/statements', { method: 'POST', body: form, signal });
}

/** SSE 공통: step·tool·partial 이벤트를 넘기고 result 를 돌려준다. error 이벤트는 ApiError(status). */
async function streamResult<T>(
  path: string,
  options: StreamOptions,
  init: { method?: 'POST'; headers?: Record<string, string>; body?: string } = {},
): Promise<T> {
  const { signal, onStep, onTool, onPartial } = options;
  const timeout = AbortSignal.timeout(STREAM_TIMEOUT_MS);
  const combined = signal ? AbortSignal.any([signal, timeout]) : timeout;

  try {
    const response = await fetch(`${BASE_URL}${path}`, {
      ...init,
      headers: { Accept: 'text/event-stream', ...init.headers },
      signal: combined,
    });
    if (!response.ok) throw new ApiError(response.status, await errorMessage(response));
    if (!response.body) throw new ApiError(502, '진행 상황을 받지 못했어요.');

    for await (const { event, data } of readSse(response.body)) {
      if (event === 'step') onStep?.(data as ProgressEvent);
      else if (event === 'tool') onTool?.(data as ToolEvent);
      else if (event === 'partial') onPartial?.(data as PartialResult);
      else if (event === 'result') return data as T;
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
