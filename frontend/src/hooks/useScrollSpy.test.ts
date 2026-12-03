import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useScrollSpy } from './useScrollSpy';

const IDS = ['spending', 'benefits', 'savings', 'plan'] as const;

/** 구획마다 화면 위에서의 위치(top)를 정한다 */
function place(tops: Record<string, number>) {
  for (const id of IDS) {
    let el = document.getElementById(id);
    if (!el) {
      el = document.createElement('section');
      el.id = id;
      document.body.append(el);
    }
    el.getBoundingClientRect = () => ({ top: tops[id] }) as DOMRect;
  }
}

describe('useScrollSpy', () => {
  beforeEach(() => {
    vi.stubGlobal('innerHeight', 1000);
    // 바로 실행하는 rAF (돌려주는 번호 0 = 기다리는 프레임 없음)
    vi.stubGlobal('requestAnimationFrame', (cb: FrameRequestCallback) => {
      cb(0);
      return 0;
    });
    Object.defineProperty(document.documentElement, 'scrollHeight', {
      value: 5000,
      configurable: true,
    });
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    document.body.innerHTML = '';
  });

  it('화면 위 30% 선을 지난 구획 가운데 마지막 것을 보고 있는 구획으로 본다', () => {
    place({ spending: -800, benefits: 200, savings: 900, plan: 1800 });
    const { result } = renderHook(() => useScrollSpy(IDS));
    expect(result.current).toBe('benefits');

    place({ spending: -2000, benefits: -1000, savings: 250, plan: 900 });
    act(() => window.dispatchEvent(new Event('scroll')));
    expect(result.current).toBe('savings');
  });

  it('아직 첫 구획이 선에 닿지 않았으면 첫 구획', () => {
    place({ spending: 600, benefits: 1400, savings: 2200, plan: 3000 });
    const { result } = renderHook(() => useScrollSpy(IDS));
    expect(result.current).toBe('spending');
  });

  it('맨 아래까지 내리면 짧은 마지막 구획도 강조한다', () => {
    place({ spending: -3000, benefits: -2000, savings: -500, plan: 500 });
    vi.stubGlobal('scrollY', 4000); // 1000 + 4000 >= 5000
    const { result } = renderHook(() => useScrollSpy(IDS));
    expect(result.current).toBe('plan');
  });

  it('꺼져 있으면 null', () => {
    place({ spending: 0, benefits: 0, savings: 0, plan: 0 });
    const { result } = renderHook(() => useScrollSpy(IDS, false));
    expect(result.current).toBeNull();
  });
});
