import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { UserPlan } from '../api/types';
import fixture from '../test/fixtures/plan-u002.json';
import { PlanHeadline } from './PlanHeadline';

const PLAN = (fixture as unknown as UserPlan).plan;
// 지금 속도(57개월)보다 계획(49개월)이 빠른 경우: '지금 속도면 … → … 줄이고 적금 들면 …'
const SLOWER = {
  ...PLAN,
  loan_option: null,
  achieves_goal: false,
  months_to_goal: 49,
  current_pace_months: 57,
};

describe('PlanHeadline', () => {
  it("거래 내역이 있으면 '새는 돈 줄이고', 항목별 입력이면 '지출 줄이고'", () => {
    const { unmount } = render(<PlanHeadline name="은별" plan={SLOWER} />);
    expect(
      screen.getByRole('heading', {
        name: '은별님, 지금 속도면 57개월 → 새는 돈 줄이고 적금 들면 49개월',
      }),
    ).toBeInTheDocument();
    unmount();

    render(<PlanHeadline plan={SLOWER} cut="지출" />);
    expect(
      screen.getByRole('heading', { name: '지금 속도면 57개월 → 지출 줄이고 적금 들면 49개월' }),
    ).toBeInTheDocument();
  });
});
