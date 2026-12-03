import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { QuickForm } from './QuickForm';

describe('QuickForm 숫자 칸', () => {
  it.each(['나이 (만)', '월 소득 (세후, 만 원)', '목표 금액 (만 원)'])(
    '%s 칸을 다 지우면 0 이 남지 않고 새로 넣은 값만 남는다',
    async (label) => {
      const user = userEvent.setup();
      render(<QuickForm onSubmit={vi.fn()} busy={false} />);
      const input = screen.getByLabelText(label);

      await user.clear(input);
      expect(input).toHaveValue(null);

      await user.type(input, '33');
      expect(input).toHaveValue(33);
    },
  );

  it('지웠다가 다시 넣은 값으로 제출한다', async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();
    render(<QuickForm onSubmit={onSubmit} busy={false} />);

    const income = screen.getByLabelText('월 소득 (세후, 만 원)');
    await user.clear(income);
    await user.type(income, '300');
    await user.click(screen.getByRole('button', { name: '혜택과 적금 찾기' }));

    expect(onSubmit).toHaveBeenCalledTimes(1);
    expect(onSubmit.mock.calls[0][0]).toMatchObject({ age: 27, monthly_income: 3_000_000 });
  });

  it('빈 칸이 있으면 제출하지 않는다', async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();
    render(<QuickForm onSubmit={onSubmit} busy={false} />);

    await user.clear(screen.getByLabelText('나이 (만)'));
    await user.click(screen.getByRole('button', { name: '혜택과 적금 찾기' }));

    expect(onSubmit).not.toHaveBeenCalled();
  });

  it('가입 중 적금을 목표에 포함하면서 가입한 달이 없으면 제출할 수 없다', async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();
    render(<QuickForm onSubmit={onSubmit} busy={false} />);

    await user.click(screen.getByText(/지출·적금 정보 더 넣기/));
    await user.click(screen.getByRole('checkbox', { name: '청년미래적금' }));
    await user.type(screen.getByLabelText('월 납입액 (만 원)'), '50');
    await user.click(screen.getByRole('checkbox', { name: '목표 금액에 포함' }));

    const button = screen.getByRole('button', { name: '혜택과 적금 찾기' });
    expect(button).toBeDisabled();
    expect(screen.getByText(/목표 금액에 포함할 청년미래적금의 가입한 달/)).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('가입한 달'), { target: { value: '2026-07' } });
    expect(button).toBeEnabled();
    await user.click(button);

    expect(onSubmit.mock.calls[0][0].enrolled_savings).toEqual([
      {
        name: '청년미래적금',
        monthly_amount: 500_000,
        start_month: '2026-07-01',
        include_in_goal: true,
      },
    ]);
  });
});
