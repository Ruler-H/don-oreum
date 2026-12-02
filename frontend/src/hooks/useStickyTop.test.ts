import { act, renderHook } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { useStickyTop } from './useStickyTop';

function element(height: number) {
  const el = document.createElement('div');
  el.getBoundingClientRect = () => ({ height }) as DOMRect;
  return el;
}

/** 훅을 띄우고 칸을 붙인다 (콜백 ref) */
function mount(height: number) {
  const hook = renderHook(() => useStickyTop());
  act(() => hook.result.current.ref(element(height)));
  return hook;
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
    const { result } = mount(700);
    expect(result.current.top).toBe(16);
  });

  it('긴 칸은 아래가 화면 바닥에 닿는 위치에서 고정된다 (은별 954px, 1366×768)', () => {
    stub(768);
    const { result } = mount(954);
    expect(result.current.top).toBe(768 - 954 - 16);
  });

  it('창 높이가 바뀌면 다시 잰다', () => {
    stub(768);
    const { result } = mount(954);
    act(() => {
      vi.stubGlobal('innerHeight', 1200);
      window.dispatchEvent(new Event('resize'));
    });
    expect(result.current.top).toBe(16);
  });

  it('칸이 없으면 고정하지 않고, 나중에 붙으면 그때 잰다 (첫 화면 → 결과)', () => {
    stub(768);
    const { result } = renderHook(() => useStickyTop());
    expect(result.current.top).toBeNull();
    act(() => result.current.ref(element(500)));
    expect(result.current.top).toBe(16);
  });

  it('크기를 잴 수 없으면 고정하지 않는다', () => {
    const { result } = mount(100);
    expect(result.current.top).toBeNull();
  });
});
