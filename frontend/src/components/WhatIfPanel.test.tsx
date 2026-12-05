import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { simulateWhatIf } from '../api/plan';
import type { UserPlan } from '../api/types';
import { DEBOUNCE_MS } from '../hooks/useWhatIf';
import fixture from '../test/fixtures/plan-u002.json';
import { WHAT_IF_BASE, whatIfResult } from '../test/whatIf';
import { PlanHeadline } from './PlanHeadline';

vi.mock('../api/plan', () => ({ simulateWhatIf: vi.fn() }));
const simulate = vi.mocked(simulateWhatIf);

// 지금 속도 31개월, 계획 17개월 (목표 12개월)
const PLAN = {
  ...(fixture as unknown as UserPlan).plan,
  loan_option: null,
  achieves_goal: false,
  months_to_goal: 17,
  current_pace_months: 31,
  what_if: WHAT_IF_BASE,
};

describe('만약에 시뮬레이터 (요약 카드)', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    simulate.mockReset();
  });
  afterEach(() => vi.useRealTimers());

  it('처음에는 계획 값을 보여 주고 요청하지 않는다', () => {
    render(<PlanHeadline name="하늘" plan={PLAN} />);

    expect(screen.getByRole('slider', { name: /새는 돈 줄이기/ })).toHaveValue('47');
    expect(screen.getByRole('slider', { name: /매달 적금/ })).toHaveValue('590000');
    expect(screen.getByText('계획대로')).toBeInTheDocument();
    expect(simulate).not.toHaveBeenCalled();
  });

  it('새는 돈을 다 줄이면 백엔드가 다시 계산한 기간으로 오름과 결과가 바뀐다', async () => {
    simulate.mockResolvedValue(whatIfResult());
    render(<PlanHeadline name="하늘" plan={PLAN} />);

    fireEvent.change(screen.getByRole('slider', { name: /새는 돈 줄이기/ }), {
      target: { value: '100' },
    });
    await act(async () => vi.advanceTimersByTime(DEBOUNCE_MS));

    expect(screen.getByText('목표까지 12개월, 목표 12개월 안에 닿아요')).toBeInTheDocument();
    expect(screen.getByText('바꿔 보면')).toBeInTheDocument();
    // 계획 기준 차이 문장은 숨긴다 (오름이 바꿔 본 값이라 헷갈리지 않게)
    expect(screen.queryByText(/계획대로 하면/)).toBeNull();
    expect(screen.getByText('100% · 매달 57만 3,534원')).toBeInTheDocument();
    // 적금 슬라이더가 저절로 움직인 이유
    expect(screen.getByRole('slider', { name: /매달 적금/ })).toHaveAccessibleDescription(
      '계획보다 더 줄인 돈만큼 적금에 더 넣었어요 (계획 59만 원)',
    );
    // 위의 계획 문장은 그대로
    expect(screen.getByRole('heading')).toHaveTextContent('17개월');
  });

  it('늦어지면 늦는 개월을 알리고, 되돌리면 계획 오름으로', async () => {
    simulate.mockResolvedValue(
      whatIfResult({
        cut_percent: 0,
        cut_amount: 0,
        monthly_deposit: 320_000,
        months: 31,
        within: false,
      }),
    );
    render(<PlanHeadline name="하늘" plan={PLAN} />);

    fireEvent.change(screen.getByRole('slider', { name: /새는 돈 줄이기/ }), {
      target: { value: '0' },
    });
    await act(async () => vi.advanceTimersByTime(DEBOUNCE_MS));
    expect(screen.getByText('목표까지 31개월, 목표 12개월보다 19개월 늦어요')).toBeInTheDocument();
    expect(
      screen.getByText('덜 줄여 남는 돈만큼만 적금에 넣었어요 (계획 59만 원)'),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '계획으로 되돌리기' }));
    expect(screen.queryByText('목표까지 31개월, 목표 12개월보다 19개월 늦어요')).toBeNull();
    expect(screen.getByText('계획대로')).toBeInTheDocument();
    expect(screen.queryByText(/적금에 넣었어요/)).toBeNull();
  });

  it('적금액을 직접 정하면 안내하지 않는다', async () => {
    simulate.mockResolvedValue(whatIfResult({ monthly_deposit: 400_000 }));
    render(<PlanHeadline name="하늘" plan={PLAN} />);

    fireEvent.change(screen.getByRole('slider', { name: /매달 적금/ }), {
      target: { value: '400000' },
    });
    await act(async () => vi.advanceTimersByTime(DEBOUNCE_MS));

    expect(screen.queryByText(/적금에 넣었어요/)).toBeNull();
  });

  it('계산 재료가 없는 예전 결과에서는 보이지 않는다', () => {
    render(<PlanHeadline name="하늘" plan={{ ...PLAN, what_if: null }} />);

    expect(screen.queryByRole('slider')).toBeNull();
  });
});
