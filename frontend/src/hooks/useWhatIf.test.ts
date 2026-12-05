import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { simulateWhatIf } from '../api/plan';
import { WHAT_IF_BASE, whatIfResult } from '../test/whatIf';
import { DEBOUNCE_MS, useWhatIf } from './useWhatIf';

vi.mock('../api/plan', () => ({ simulateWhatIf: vi.fn() }));
const simulate = vi.mocked(simulateWhatIf);

describe('useWhatIf', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    simulate.mockReset();
    simulate.mockResolvedValue(whatIfResult());
  });
  afterEach(() => vi.useRealTimers());

  it('계획 그대로면 요청하지 않는다', () => {
    const { result } = renderHook(() => useWhatIf(WHAT_IF_BASE));

    act(() => vi.advanceTimersByTime(1_000));
    expect(simulate).not.toHaveBeenCalled();
    expect(result.current.result).toBeNull();
  });

  it('슬라이더를 연달아 움직이면 마지막 값만 백엔드에 보낸다', async () => {
    const { result } = renderHook(() => useWhatIf(WHAT_IF_BASE));

    act(() => result.current.setCut(30));
    act(() => result.current.setCut(60));
    act(() => result.current.setCut(100));
    expect(result.current.pending).toBe(true);
    await act(async () => vi.advanceTimersByTime(DEBOUNCE_MS));

    expect(simulate).toHaveBeenCalledTimes(1);
    expect(simulate.mock.calls[0][0]).toEqual({
      base: WHAT_IF_BASE,
      cut_percent: 100,
      monthly_deposit: null,
      loan_ratio: null,
    });
    expect(result.current.result?.months).toBe(12);
    expect(result.current.pending).toBe(false);
  });

  it('줄이는 비율을 바꾸면 적금액은 다시 자동으로, 되돌리면 계획', async () => {
    const { result } = renderHook(() => useWhatIf(WHAT_IF_BASE));

    act(() => result.current.setDeposit(400_000));
    act(() => result.current.setCut(80));
    expect(result.current.params).toEqual({ cut: 80, deposit: null, loan: null });
    await act(async () => vi.advanceTimersByTime(DEBOUNCE_MS));

    act(() => result.current.reset());
    expect(result.current.touched).toBe(false);
    expect(result.current.result).toBeNull();
  });

  it('계산에 실패하면 실패로 알린다', async () => {
    simulate.mockRejectedValue(new Error('network'));
    const { result } = renderHook(() => useWhatIf(WHAT_IF_BASE));

    act(() => result.current.setDeposit(300_000));
    await act(async () => vi.advanceTimersByTime(DEBOUNCE_MS));

    expect(result.current.failed).toBe(true);
  });
});
