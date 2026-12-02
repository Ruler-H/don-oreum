// 백엔드 호출 공통 처리: 기본 URL, 타임아웃, 오류 변환
export const BASE_URL = import.meta.env.VITE_API_BASE_URL ?? '';
export const DEFAULT_TIMEOUT_MS = 60_000;

export const TIMEOUT_MESSAGE = '응답이 너무 오래 걸려요. 잠시 뒤 다시 시도해 주세요.';

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

type RequestOptions = {
  method?: 'GET' | 'POST';
  body?: unknown;
  signal?: AbortSignal;
  timeoutMs?: number;
};

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = 'GET', body, signal, timeoutMs = DEFAULT_TIMEOUT_MS } = options;
  const timeout = AbortSignal.timeout(timeoutMs);
  const combined = signal ? AbortSignal.any([signal, timeout]) : timeout;

  let response: Response;
  try {
    // 파일(FormData)은 브라우저가 multipart 경계를 넣도록 Content-Type 을 비워 둔다
    const form = body instanceof FormData;
    response = await fetch(`${BASE_URL}${path}`, {
      method,
      headers: body === undefined || form ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : form ? body : JSON.stringify(body),
      signal: combined,
    });
  } catch (error) {
    if (timeout.aborted) {
      throw new ApiError(408, TIMEOUT_MESSAGE);
    }
    throw error;
  }

  if (!response.ok) {
    throw new ApiError(response.status, await errorMessage(response));
  }
  return (await response.json()) as T;
}

export async function errorMessage(response: Response): Promise<string> {
  try {
    const data: unknown = await response.json();
    if (data && typeof data === 'object' && 'detail' in data && typeof data.detail === 'string') {
      return data.detail;
    }
  } catch {
    // JSON 이 아닌 오류 응답
  }
  return `요청에 실패했어요 (${response.status}).`;
}
