import { render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { UserPlan } from '../api/types';
import fixture from '../test/fixtures/plan-u002.json';
import * as spy from '../hooks/useScrollSpy';
import { OreumSteps } from './OreumSteps';

const PLAN = fixture as unknown as UserPlan;

describe('OreumSteps', () => {
  afterEach(() => vi.restoreAllMocks());

  it('결과가 나오면 단계 이름은 구획으로 가는 탭이고, 보고 있는 구획의 탭과 깃발을 표시한다', () => {
    vi.spyOn(spy, 'useScrollSpy').mockReturnValue('savings');
    const { container } = render(<OreumSteps plan={PLAN} events={null} />);

    const tab = screen.getByRole('link', { name: '적금 시작' });
    expect(tab).toHaveAttribute('href', '#savings');
    expect(tab).toHaveClass('steps__tab');
    expect(tab).toHaveAttribute('aria-current', 'location');
    expect(screen.getByRole('link', { name: '지출 점검' })).not.toHaveAttribute('aria-current');
    // 깃발은 세 번째(0부터 2) 단계 위
    const list = container.querySelector('.steps__list') as HTMLElement;
    expect(list.style.getPropertyValue('--active')).toBe('2');
    expect(container.querySelector('.steps__flag')).not.toBeNull();
  });

  it('진행 중(결과 전)에는 탭·깃발 없이 이름만', () => {
    const { container } = render(<OreumSteps plan={null} events={[]} />);

    expect(screen.queryByRole('link')).not.toBeInTheDocument();
    expect(container.querySelector('.steps__flag')).toBeNull();
  });
});
