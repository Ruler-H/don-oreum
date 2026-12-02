import { act, renderHook } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { useFitsViewport } from './useFitsViewport';

function element(height: number) {
  const el = document.createElement('div');
  el.getBoundingClientRect = () => ({ height }) as DOMRect;
  return { current: el };
}

describe('useFitsViewport', () => {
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

  it('요소가 화면 높이 안에 들어오면 고정한다 (1920×1080)', () => {
    stub(1080);
    const { result } = renderHook(() => useFitsViewport(element(900)));
    expect(result.current).toBe(true);
  });

  it('노트북 화면(1366×768)에서 넘치면 고정을 푼다', () => {
    stub(768);
    const { result } = renderHook(() => useFitsViewport(element(900)));
    expect(result.current).toBe(false);
  });

  it('창 높이가 바뀌면 다시 잰다', () => {
    stub(768);
    const { result } = renderHook(() => useFitsViewport(element(900)));
    expect(result.current).toBe(false);
    act(() => {
      vi.stubGlobal('innerHeight', 1200);
      window.dispatchEvent(new Event('resize'));
    });
    expect(result.current).toBe(true);
  });

  it('크기를 잴 수 없으면 고정하지 않는다', () => {
    const { result } = renderHook(() => useFitsViewport(element(100)));
    expect(result.current).toBe(false);
  });
});
