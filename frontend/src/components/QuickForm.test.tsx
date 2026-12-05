import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import * as planApi from '../api/plan';
import type { Statement } from '../api/types';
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
    await user.click(screen.getByRole('button', { name: '지출 점검부터 계획까지 만들기' }));

    expect(onSubmit).toHaveBeenCalledTimes(1);
    expect(onSubmit.mock.calls[0][0]).toMatchObject({ age: 27, monthly_income: 3_000_000 });
  });

  it('빈 칸이 있으면 제출하지 않는다', async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();
    render(<QuickForm onSubmit={onSubmit} busy={false} />);

    await user.clear(screen.getByLabelText('나이 (만)'));
    await user.click(screen.getByRole('button', { name: '지출 점검부터 계획까지 만들기' }));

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

    const button = screen.getByRole('button', { name: '지출 점검부터 계획까지 만들기' });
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

describe('QuickForm 거래 내역으로 월 소득 채우기', () => {
  afterEach(() => vi.restoreAllMocks());

  it('통장 내역을 올리면 입금에서 찾은 월 수입(백엔드 값)으로 월 소득을 채우고, 고치면 안내를 거둔다', async () => {
    const user = userEvent.setup();
    const statement = {
      files: ['bank.xls'],
      period_start: '2026-09-01',
      period_end: '2026-09-30',
      months: 1,
      transactions: [
        {
          tx_id: 's0001',
          tx_at: '2026-09-01T12:00:00',
          time_known: true,
          amount: 9_000,
          merchant: '동네 식당',
          category: '식비',
          subcategory: '외식',
          payment_method: '체크카드',
          is_recurring: false,
        },
      ],
      time_known: true,
      skipped_count: 0,
      ai_classified_count: 0,
      monthly_spending: 9_000,
      categories: [],
      saving_transfers_monthly: 0,
      bank_included: true,
      detected_savings: [],
      set_aside: [],
      monthly_income: 3_687_590,
      incomes: [],
    } as Statement;
    vi.spyOn(planApi, 'uploadStatements').mockResolvedValue(statement);
    render(<QuickForm onSubmit={vi.fn()} busy={false} />);

    await user.click(screen.getByText('지출·적금 정보 더 넣기'));
    await user.click(screen.getByRole('radio', { name: '거래 내역 파일' }));
    await user.upload(screen.getByLabelText('파일 고르기'), new File(['x'], 'bank.xls'));

    const income = screen.getByLabelText('월 소득 (세후, 만 원)');
    expect(await screen.findByText(/통장 입금.*에서 찾은 월 수입이에요/)).toBeInTheDocument();
    expect(income).toHaveValue(369);
    expect(income).toHaveAccessibleDescription(/통장 입금/);

    await user.clear(income);
    await user.type(income, '350');
    expect(screen.queryByText(/에서 찾은 월 수입이에요/)).toBeNull();
  });

  it('적금일 수 있는 이체를 고르면 그 월평균(백엔드 값)을 그 밖의 적금에 더한다', async () => {
    const user = userEvent.setup();
    const statement = {
      files: ['bank.xls'],
      period_start: '2026-09-01',
      period_end: '2026-09-30',
      months: 1,
      transactions: [
        {
          tx_id: 's0001',
          tx_at: '2026-09-01T12:00:00',
          time_known: true,
          amount: 9_000,
          merchant: '동네 식당',
          category: '식비',
          subcategory: '외식',
          payment_method: '체크카드',
          is_recurring: false,
        },
      ],
      time_known: true,
      skipped_count: 0,
      ai_classified_count: 0,
      monthly_spending: 9_000,
      categories: [],
      saving_transfers_monthly: 100_000, // 이름으로 찾은 적금 이체
      bank_included: true,
      detected_savings: [],
      set_aside: [],
      monthly_income: null,
      incomes: [],
      saving_candidates: [
        {
          key: 'c1',
          recipient: '110222333444',
          amount: 500_000,
          count: 1,
          last_at: '2026-09-30',
          auto_debit: true,
          monthly_amount: 500_000,
        },
        {
          key: 'c2',
          recipient: '220333444555',
          amount: 100_000,
          count: 1,
          last_at: '2026-09-28',
          auto_debit: true,
          monthly_amount: 100_000,
        },
      ],
    } as Statement;
    vi.spyOn(planApi, 'uploadStatements').mockResolvedValue(statement);
    const onSubmit = vi.fn();
    render(<QuickForm onSubmit={onSubmit} busy={false} />);

    await user.click(screen.getByText('지출·적금 정보 더 넣기'));
    await user.click(screen.getByRole('radio', { name: '거래 내역 파일' }));
    await user.upload(screen.getByLabelText('파일 고르기'), new File(['x'], 'bank.xls'));

    const other = screen.getByLabelText('그 밖의 적금·저축 (월 합계, 만 원)');
    expect(await screen.findByText('적금일 수 있는 이체 2건')).toBeInTheDocument();
    expect(other).toHaveValue(10); // 고르기 전: 이름으로 찾은 적금 이체만

    await user.click(screen.getByRole('checkbox', { name: /110222333444/ }));
    expect(other).toHaveValue(60);
    await user.click(screen.getByRole('checkbox', { name: /220333444555/ }));
    expect(other).toHaveValue(70);
    await user.click(screen.getByRole('checkbox', { name: /110222333444/ }));
    expect(other).toHaveValue(20);

    // 통장 밖에서 내는 고정비 (만 원 → 원)
    await user.type(screen.getByLabelText('보험 (월, 만 원)'), '8');

    await user.click(screen.getByRole('button', { name: '지출 점검부터 계획까지 만들기' }));
    expect(onSubmit.mock.calls[0][0]).toMatchObject({
      other_savings_monthly: 200_000,
      fixed_costs: [{ category: '보험', monthly_amount: 80_000 }],
    });
  });
});
