import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { QuickPlan } from '../api/types';
import { EnrolledInGoalList } from './EnrolledInGoalList';

type Item = NonNullable<QuickPlan['enrolled_in_goal']>[number];

const FUTURE: Item = {
  name: '청년미래적금',
  monthly_amount: 500_000,
  start_month: '2026-07-01',
  paid_months: 17,
  matures_on: '2029-07-01',
  matured: false,
  principal: 8_500_000,
  interest: 0,
  contribution: 0,
  amount: 8_500_000,
  note: '만기(2029년 7월)가 목표 시점 뒤라 목표 시점까지 낸 원금만 넣었어요.',
};

const quick = (items: Item[]) => ({
  enrolled_in_goal: items,
  goal_amount: 20_000_000,
  goal: { description: 'x', target_amount: 11_500_000, months: 12 },
});

describe('EnrolledInGoalList', () => {
  it('원래 목표와 새로 모을 돈, 적금마다 쌓일 돈과 계산 방법을 백엔드 값 그대로 보여 준다', () => {
    render(<EnrolledInGoalList quick={quick([FUTURE])} />);

    expect(screen.getByText(/목표 2,000만 원 중/)).toHaveTextContent('새로 모을 돈 1,150만 원');
    const item = screen.getByText('청년미래적금', { exact: false }).closest('li')!;
    expect(item).toHaveTextContent('월 50만 원 · 17개월');
    expect(item).toHaveTextContent('850만 원');
    expect(item).toHaveTextContent('목표 시점까지 낸 원금만');
    expect(item).not.toHaveTextContent('정부 기여금'); // 만기 전이면 원금만
  });

  it('만기가 목표 전이면 원금·이자·기여금을 나눠 보여 준다', () => {
    const matured = {
      ...FUTURE,
      matured: true,
      paid_months: 36,
      principal: 18_000_000,
      interest: 1_387_500,
      contribution: 1_080_000,
      amount: 20_467_500,
    };
    render(<EnrolledInGoalList quick={quick([matured])} />);

    expect(
      screen.getByText(/원금 1,800만 원 \+ 이자 138만 7,500원 \+ 정부 기여금 108만 원/),
    ).toBeInTheDocument();
  });

  it('포함한 적금이 없으면 그리지 않는다', () => {
    const { container } = render(<EnrolledInGoalList quick={quick([])} />);
    expect(container).toBeEmptyDOMElement();
  });
});
