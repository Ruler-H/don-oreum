import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from './client';
import { streamPlan, streamQuickPlan, uploadStatements } from './plan';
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

  it('입력을 JSON 본문으로 POST 해 같은 SSE 형식으로 받는다', async () => {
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
      category_spending: [{ category: '식비', monthly_amount: 400_000 }],
      other_savings_monthly: 0,
    });

    expect(result).toEqual({ monthly_deposit: 500000 });
    const [url, init] = fetch.mock.calls[0];
    expect(url).toBe('/api/quick-plan/stream');
    expect(init?.method).toBe('POST');
    const body = JSON.parse(String(init?.body)) as Record<string, unknown>;
    expect(body.region).toBe('서귀포시');
    expect(body.category_spending).toEqual([{ category: '식비', monthly_amount: 400_000 }]);
    // 입력하지 않은 항목(null)은 보내지 않는다
    expect('company_size' in body).toBe(false);
  });
});

describe('uploadStatements', () => {
  afterEach(() => vi.restoreAllMocks());

  it('파일을 files 필드로 multipart 전송하고 Content-Type 은 브라우저에 맡긴다', async () => {
    const fetch = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValue(new Response(JSON.stringify({ months: 1 }), { status: 200 }));
    const file = new File(['a,b'], 'card.csv', { type: 'text/csv' });

    const result = await uploadStatements([file]);

    expect(result).toEqual({ months: 1 });
    const [url, init] = fetch.mock.calls[0];
    expect(url).toBe('/api/statements');
    expect(init?.headers).toBeUndefined();
    const body = init?.body;
    expect(body).toBeInstanceOf(FormData);
    expect((body as FormData).getAll('files')).toHaveLength(1);
  });

  it('읽을 수 없는 파일은 서버 메시지 그대로 ApiError(422)', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ detail: 'card.xls: 예전 엑셀 형식' }), { status: 422 }),
    );

    await expect(uploadStatements([new File([''], 'card.xls')])).rejects.toEqual(
      new ApiError(422, 'card.xls: 예전 엑셀 형식'),
    );
  });
});
