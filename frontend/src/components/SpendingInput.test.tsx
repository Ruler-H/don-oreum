import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '../api/client';
import * as planApi from '../api/plan';
import type { Statement } from '../api/types';
import {
  categoryInputs,
  chosenTransactions,
  NO_SPENDING,
  periodLabel,
  type SpendingValue,
} from '../lib/spending';
import { SpendingInput } from './SpendingInput';

const STATEMENT: Statement = {
  files: ['card.csv'],
  period_start: '2026-09-01',
  period_end: '2026-11-29',
  months: 3,
  transactions: [
    {
      tx_id: 's0001',
      tx_at: '2026-09-01T23:10:00',
      time_known: true,
      amount: 24_000,
      merchant: '배달의민족',
      category: '식비',
      subcategory: '배달',
      payment_method: '신용카드',
      is_recurring: false,
    },
  ],
  time_known: true,
  skipped_count: 2,
  ai_classified_count: 0,
  saving_transfers_monthly: 0,
  monthly_spending: 1_358_824,
  categories: [{ category: '식비', monthly_amount: 600_000, share: 0.44 }],
  set_aside: [
    {
      reason: 'loan',
      tx: {
        tx_id: 's0002',
        tx_at: '2026-11-09T10:00:00',
        time_known: true,
        amount: 3_400_000,
        merchant: '농협은행(주)JDC',
        category: '대출상환',
        subcategory: '대출상환',
        payment_method: '계좌이체',
        is_recurring: false,
      },
    },
  ],
};

function Harness({ onValue }: { onValue?: (v: SpendingValue) => void }) {
  const [value, setValue] = useState<SpendingValue>(NO_SPENDING);
  return (
    <SpendingInput
      value={value}
      onChange={(v) => {
        setValue(v);
        onValue?.(v);
      }}
      onBusy={() => {}}
    />
  );
}

describe('SpendingInput', () => {
  afterEach(() => vi.restoreAllMocks());

  it('파일을 고르면 서버가 읽은 기간·건수·월평균(백엔드 값)을 보여 준다', async () => {
    const upload = vi.spyOn(planApi, 'uploadStatements').mockResolvedValue(STATEMENT);
    const onValue = vi.fn();
    render(<Harness onValue={onValue} />);

    await userEvent.click(screen.getByRole('radio', { name: '거래 내역 파일' }));
    const file = new File(['x'], 'card.csv', { type: 'text/csv' });
    await userEvent.upload(screen.getByLabelText('파일 고르기'), file);

    expect(upload).toHaveBeenCalledWith([file], expect.any(AbortSignal));
    expect(await screen.findByText('card.csv')).toBeInTheDocument();
    expect(
      screen.getByText(/2026\.9\.1~11\.29 \(3개월 평균\) · 지출 1건 · 월평균/),
    ).toBeInTheDocument();
    expect(screen.getByText('135만 8,824원')).toBeInTheDocument();
    expect(screen.getByText(/2건은 지출에서 뺐어요/)).toBeInTheDocument();
    expect(onValue).toHaveBeenLastCalledWith(
      expect.objectContaining({ mode: 'statement', statement: STATEMENT }),
    );
  });

  it('빼 둔 출금을 체크하면 지출에 넣고 서버가 월평균을 다시 낸다', async () => {
    vi.spyOn(planApi, 'uploadStatements').mockResolvedValue(STATEMENT);
    const preview = vi.spyOn(planApi, 'previewStatement').mockResolvedValue({
      period_start: '2026-09-01',
      period_end: '2026-11-29',
      months: 3,
      monthly_spending: 2_492_157,
      categories: [{ category: '대출상환', monthly_amount: 1_133_333, share: 0.45 }],
    });
    const onValue = vi.fn();
    render(<Harness onValue={onValue} />);
    await userEvent.click(screen.getByRole('radio', { name: '거래 내역 파일' }));
    await userEvent.upload(screen.getByLabelText('파일 고르기'), new File(['x'], 'bank.xls'));

    const loan = await screen.findByRole('checkbox', { name: /농협은행\(주\)JDC/ });
    expect(loan).not.toBeChecked();
    expect(screen.getByText('대출 상환')).toBeInTheDocument();
    expect(screen.getByText(/지출 1건/)).toBeInTheDocument();

    await userEvent.click(loan);

    // 남긴 거래 + 넣은 출금을, 올린 파일 전체 기간으로 다시 계산
    expect(preview).toHaveBeenCalledWith(
      [STATEMENT.transactions[0], STATEMENT.set_aside![0].tx],
      STATEMENT,
      expect.any(AbortSignal),
    );
    expect(await screen.findByText('249만 2,157원')).toBeInTheDocument();
    expect(screen.getByText(/지출 2건/)).toBeInTheDocument();
    const last = onValue.mock.lastCall?.[0] as SpendingValue;
    expect(chosenTransactions(last).map((t) => t.tx_id)).toEqual(['s0001', 's0002']);

    // 다시 빼면 서버를 부르지 않고 처음 값으로
    await userEvent.click(loan);
    expect(await screen.findByText('135만 8,824원')).toBeInTheDocument();
    expect(preview).toHaveBeenCalledTimes(1);
  });

  it('읽을 수 없는 파일이면 서버가 알려 준 이유를 보여 준다', async () => {
    vi.spyOn(planApi, 'uploadStatements').mockRejectedValue(
      new ApiError(422, 'card.xls: 예전 엑셀 형식(.xls)은 읽지 못해요.'),
    );
    render(<Harness />);

    await userEvent.click(screen.getByRole('radio', { name: '거래 내역 파일' }));
    await userEvent.upload(screen.getByLabelText('파일 고르기'), new File(['x'], 'card.xls'), {
      applyAccept: false,
    });

    expect(await screen.findByRole('alert')).toHaveTextContent('예전 엑셀 형식');
  });

  it('항목별 입력 칸은 만 원 단위', async () => {
    render(<Harness />);
    await userEvent.click(screen.getByRole('radio', { name: '항목별로 입력' }));
    expect(screen.getByText('한 달 기준, 만 원 단위')).toBeInTheDocument();
    expect(screen.getByText(/새는 돈 찾기는 거래 내역이 있어야/)).toBeInTheDocument();
  });
});

describe('lib/spending', () => {
  it('항목별 입력(만 원)을 원으로, 0·빈 칸은 뺀다', () => {
    expect(categoryInputs({ 주거: 50, 카페: 0, 쇼핑: undefined })).toEqual([
      { category: '주거', monthly_amount: 500_000 },
    ]);
  });

  it('기간 표기: 해가 바뀌면 끝 날짜에도 연도', () => {
    expect(periodLabel({ period_start: '2026-11-15', period_end: '2027-01-10', months: 2 })).toBe(
      '2026.11.15~2027.1.10 (2개월 평균)',
    );
  });
});
