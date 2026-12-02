import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import type { EnrolledSaving } from '../api/types';
import { fromEnrolled, toEnrolled, type EnrolledValue } from '../lib/enrolled';
import { EnrolledSavingsInput } from './EnrolledSavingsInput';

function Harness({
  detected,
  onValue,
}: {
  detected?: EnrolledSaving['name'][];
  onValue?: (v: EnrolledValue) => void;
}) {
  const [value, setValue] = useState<EnrolledValue>({});
  const [other, setOther] = useState<number | undefined>();
  return (
    <EnrolledSavingsInput
      value={value}
      other={other}
      onOther={setOther}
      detected={detected}
      onChange={(v) => {
        setValue(v);
        onValue?.(v);
      }}
    />
  );
}

describe('EnrolledSavingsInput', () => {
  it('체크하면 월 납입액 칸이 열리고, 백엔드 계약(원)으로 바꾼다', async () => {
    const onValue = vi.fn();
    render(<Harness onValue={onValue} />);

    expect(screen.queryByLabelText('월 납입액 (만 원)')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('checkbox', { name: '청년미래적금' }));
    await userEvent.type(screen.getByLabelText('월 납입액 (만 원)'), '50');

    const last = onValue.mock.lastCall?.[0] as EnrolledValue;
    expect(toEnrolled(last)).toEqual([{ name: '청년미래적금', monthly_amount: 500_000 }]);

    await userEvent.click(screen.getByRole('checkbox', { name: '청년미래적금' }));
    expect(toEnrolled(onValue.mock.lastCall?.[0] as EnrolledValue)).toEqual([]);
  });

  it('올린 내역에 정책 적금 납입이 보이면 체크하라고 알리고, 체크하면 알림을 지운다', async () => {
    render(<Harness detected={['청년미래적금']} />);

    expect(screen.getByRole('status')).toHaveTextContent('청년미래적금 납입이 보여요');
    await userEvent.click(screen.getByRole('checkbox', { name: '청년미래적금' }));
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });

  it('조건 바꾸기로 돌아오면 넣은 값을 되살린다 (납입액 모름은 0원)', () => {
    expect(fromEnrolled([{ name: '청년도약계좌', monthly_amount: 700_000 }])).toEqual({
      청년도약계좌: 70,
    });
    expect(toEnrolled({ 청년내일저축계좌: undefined })).toEqual([
      { name: '청년내일저축계좌', monthly_amount: 0 },
    ]);
  });
});
