import { act, renderHook } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { useStickyTop } from './useStickyTop';

function element(height: number) {
  const el = document.createElement('div');
  el.getBoundingClientRect = () => ({ height }) as DOMRect;
  return { current: el };
}

describe('useStickyTop', () => {
  let notify: () => void = () => {};
  afterEach(() => vi.unstubAllGlobals());

  function stub(innerHeight: number) {
    vi.stubGlobal('innerHeight', innerHeight);
    vi.stubGlobal(
      'ResizeObserver',
      class {
        constructor(cb: () => void) {
          notify = cb;
        }
        observe() {
          notify();
        }
        disconnect() {}
      },
    );
  }

  it('화면에 들어오는 칸은 맨 위에 붙는다 (하늘·바다)', () => {
    stub(768);
    const { result } = renderHook(() => useStickyTop(element(700)));
    expect(result.current).toBe(16);
  });

  it('긴 칸은 아래가 화면 바닥에 닿는 위치에서 고정된다 (은별 954px, 1366×768)', () => {
    stub(768);
    const { result } = renderHook(() => useStickyTop(element(954)));
    expect(result.current).toBe(768 - 954 - 16);
  });

  it('창 높이가 바뀌면 다시 잰다', () => {
    stub(768);
    const { result } = renderHook(() => useStickyTop(element(954)));
    act(() => {
      vi.stubGlobal('innerHeight', 1200);
      window.dispatchEvent(new Event('resize'));
    });
    expect(result.current).toBe(16);
  });

  it('크기를 잴 수 없으면 고정하지 않는다', () => {
    const { result } = renderHook(() => useStickyTop(element(100)));
    expect(result.current).toBeNull();
  });
});
