import { render, screen } from '@testing-library/react';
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

  it('움직임을 허용해도 문장 속 숫자는 처음부터 최종 값이다 (0개월로 보이지 않게)', () => {
    vi.stubGlobal(
      'matchMedia',
      vi.fn(() => ({ matches: false }) as unknown as MediaQueryList),
    );
    vi.useFakeTimers({ toFake: ['requestAnimationFrame', 'cancelAnimationFrame', 'performance'] });
    render(<h2>{emphasizeNumbers('직접 모을 600만 원은 12개월이면 모여요')}</h2>);

    expect(screen.getByRole('heading')).toHaveTextContent('직접 모을 600만 원은 12개월이면 모여요');
  });
});
