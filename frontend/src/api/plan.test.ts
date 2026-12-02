import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from './client';
import { streamPlan, streamQuickPlan } from './plan';
import { parseBlock } from './sse';

function sseResponse(chunks: string[], init: ResponseInit = {}) {
  const encoder = new TextEncoder();
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
      controller.close();
    },
  });
  return new Response(body, { headers: { 'Content-Type': 'text/event-stream' }, ...init });
}

const START = { status: 'start', agent: 'data', step: '데이터 조회', at: 0, seconds: null };

describe('streamPlan', () => {
  afterEach(() => vi.restoreAllMocks());

  it('step 이벤트마다 onStep 을 부르고 result 를 돌려준다 (이벤트가 청크 경계에 걸쳐도)', async () => {
    const step = `event: step\ndata: ${JSON.stringify(START)}\n\n`;
    const result = `event: result\ndata: {"total_seconds": 1.5}\n\n`;
    const fetch = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValue(
        sseResponse([': keep-alive\n\n', step.slice(0, 20), step.slice(20) + result]),
      );
    const onStep = vi.fn();

    const plan = await streamPlan('u002', { onStep });

    expect(plan).toEqual({ total_seconds: 1.5 });
    expect(onStep).toHaveBeenCalledExactlyOnceWith(START);
    expect(fetch.mock.calls[0][0]).toBe('/api/users/u002/plan/stream');
  });

  it('error 이벤트는 ApiError(status) 로 바꾼다', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      sseResponse(['event: error\ndata: {"status": 404, "message": "없음"}\n\n']),
    );

    await expect(streamPlan('u999')).rejects.toEqual(new ApiError(404, '없음'));
  });

  it('결과 없이 끊기면 502, 시작부터 실패하면 그 상태 코드', async () => {
    vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(sseResponse([`event: step\ndata: ${JSON.stringify(START)}\n\n`]))
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ detail: '잘못된 요청' }), { status: 422 }),
      );

    await expect(streamPlan('u001')).rejects.toMatchObject({ status: 502 });
    await expect(streamPlan('u001')).rejects.toEqual(new ApiError(422, '잘못된 요청'));
  });
});

describe('parseBlock', () => {
  it('주석 줄만 있으면 null, 여러 data 줄은 이어 붙인다', () => {
    expect(parseBlock(': keep-alive')).toBeNull();
    expect(parseBlock('event: x\ndata: [1,\ndata: 2]')).toEqual({ event: 'x', data: [1, 2] });
  });
});

describe('streamQuickPlan', () => {
  afterEach(() => vi.restoreAllMocks());

  it('입력을 쿼리로 붙여 같은 SSE 형식으로 받는다', async () => {
    const fetch = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValue(sseResponse(['event: result\ndata: {"monthly_deposit": 500000}\n\n']));

    const result = await streamQuickPlan({
      age: 27,
      region: '서귀포시',
      monthly_income: 2_400_000,
      goal_amount: 6_000_000,
      goal_months: 12,
      housing: '월세',
      marital_status: '미혼',
      household_size: 1,
      employment_type: '정규직',
      company_size: null,
      workplace_region: null,
    });

    expect(result).toEqual({ monthly_deposit: 500000 });
    const url = new URL(String(fetch.mock.calls[0][0]), 'http://x');
    expect(url.pathname).toBe('/api/quick-plan/stream');
    expect(url.searchParams.get('region')).toBe('서귀포시');
    expect(url.searchParams.get('monthly_income')).toBe('2400000');
    expect(url.searchParams.get('employment_type')).toBe('정규직');
    // 입력하지 않은 항목(null)은 'null' 글자로 보내지 않고 뺀다
    expect(url.searchParams.has('company_size')).toBe(false);
  });
});
