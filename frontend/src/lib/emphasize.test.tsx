import { act, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { emphasizeNumbers } from './emphasize';

describe('emphasizeNumbers', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.useRealTimers();
  });

  it('핵심 숫자만 강조하고 글자는 그대로 둔다', () => {
    render(<h2>{emphasizeNumbers('지금 속도면 31개월 → 적금 들면 17개월, 매달 129만 원')}</h2>);

    const heading = screen.getByRole('heading');
    expect(heading).toHaveTextContent('지금 속도면 31개월 → 적금 들면 17개월, 매달 129만 원');
    expect([...heading.querySelectorAll('em')].map((e) => e.textContent)).toEqual([
      '31개월',
      '17개월',
      '129만 원',
    ]);
  });

  it('개월은 0에서 올라가고, 화면 읽기 프로그램에는 처음부터 최종 값을 알린다', () => {
    vi.stubGlobal(
      'matchMedia',
      vi.fn(() => ({ matches: false }) as unknown as MediaQueryList),
    );
    vi.useFakeTimers({ toFake: ['requestAnimationFrame', 'cancelAnimationFrame', 'performance'] });
    render(<h2>{emphasizeNumbers('목표까지 17개월')}</h2>);

    const num = screen.getByRole('heading').querySelector('em')!;
    expect(num.querySelector('[aria-label="17"]')).not.toBeNull();
    expect(num).toHaveTextContent('0개월');

    act(() => vi.advanceTimersByTime(1_000));
    expect(num).toHaveTextContent('17개월');
  });
});
