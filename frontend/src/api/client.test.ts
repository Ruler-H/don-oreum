import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError, request } from './client';

function respond(status: number, body: unknown) {
  return vi.spyOn(globalThis, 'fetch').mockResolvedValue(
    new Response(JSON.stringify(body), {
      status,
      headers: { 'Content-Type': 'application/json' },
    }),
  );
}

describe('request', () => {
  afterEach(() => vi.restoreAllMocks());

  it('같은 출처 경로로 JSON 을 보내고 받는다', async () => {
    const fetch = respond(200, { ok: true });

    await expect(request('/api/x', { method: 'POST', body: { a: 1 } })).resolves.toEqual({
      ok: true,
    });
    const [url, init] = fetch.mock.calls[0];
    expect(url).toBe('/api/x');
    expect(init?.method).toBe('POST');
    expect(init?.body).toBe('{"a":1}');
  });

  it('오류 응답은 status 와 detail 을 담은 ApiError', async () => {
    respond(404, { detail: '사용자를 찾을 수 없습니다.' });

    const error = await request('/api/x').catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 404, message: '사용자를 찾을 수 없습니다.' });
  });

  it('시간이 넘으면 408 ApiError', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(
      (_url, init) =>
        new Promise((_resolve, reject) => {
          init?.signal?.addEventListener('abort', () => reject(init.signal?.reason));
        }),
    );

    await expect(request('/api/x', { timeoutMs: 10 })).rejects.toMatchObject({ status: 408 });
  });
});
