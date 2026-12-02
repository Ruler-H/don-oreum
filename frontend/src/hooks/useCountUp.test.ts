import { act, renderHook } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { useCountUp } from './useCountUp';

function allowMotion(reduce: boolean) {
  vi.stubGlobal(
    'matchMedia',
    vi.fn(() => ({ matches: reduce }) as unknown as MediaQueryList),
  );
}

describe('useCountUp', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.useRealTimers();
  });

  it('동작 줄이기 설정이면 바로 최종 값', () => {
    allowMotion(true);
    const { result } = renderHook(() => useCountUp(3_682_490));
    expect(result.current).toBe(3_682_490);
  });

  it('0 에서 올라가 정확히 최종 값에서 멈춘다', () => {
    allowMotion(false);
    vi.useFakeTimers({ toFake: ['requestAnimationFrame', 'cancelAnimationFrame', 'performance'] });
    const { result } = renderHook(() => useCountUp(1_000_000, 900));
    expect(result.current).toBe(0);

    act(() => vi.advanceTimersByTime(300));
    expect(result.current).toBeGreaterThan(0);
    expect(result.current).toBeLessThan(1_000_000);

    act(() => vi.advanceTimersByTime(1_000));
    expect(result.current).toBe(1_000_000);
  });
});
