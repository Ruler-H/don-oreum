import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { PolicySavingsOption } from '../api/types';
import { PolicyHighlight } from './PlanHeadline';
import { PolicySavingsCompare } from './PolicySavingsCompare';

// 회사 규모를 중소기업으로 넣어 우대형(기여금 12%)으로 계산한 결과 (숫자는 백엔드 값)
const APPLIED: PolicySavingsOption = {
  benefit_id: 'future',
  name: '청년미래적금',
  monthly_deposit: 500_000,
  monthly_limit: 500_000,
  term_months: 36,
  base_rate: 5,
  contribution_rate: 12,
  preferred_applied: true,
  preferred_contribution_rate: 12,
  interest: 1_387_500,
  government_contribution: 2_160_000,
  maturity_amount: 21_547_500,
  compare_product_code: 'KAKAO',
  compare_bank_name: '카카오뱅크',
  compare_product_name: '카카오뱅크 AI 목표적금',
  compare_rate: 5,
  compare_after_tax_interest: 1_173_800,
  compare_maturity_amount: 19_173_800,
  extra_amount: 2_373_700,
  open_now: false,
  application_note: null,
  notes: [],
  source_url: null,
  preferred_extra_contribution: null,
  preferred_note: '회사 규모(중소기업)와 소득으로 우대형 기여금을 계산했어요.',
};

describe('PolicySavingsCompare', () => {
  it('회사 규모가 중소기업이면 조건문 대신 우대형 기여금으로 계산한 값을 보여 준다', () => {
    render(<PolicySavingsCompare option={APPLIED} />);

    expect(screen.getByRole('row', { name: /정부 기여금/ })).toHaveTextContent(
      '216만 원납입액의 12% · 우대형',
    );
    expect(
      screen.getByText(/중소기업 재직이라 우대형\(기여금 12%\)으로 계산했어요/),
    ).toHaveTextContent('정부 기여금 216만 원');
    expect(screen.queryByText(/회사가 중소기업이면/)).not.toBeInTheDocument();
  });

  it('연 소득이 기여금 대상을 넘으면 기여금 칸에 0원 대신 없음·비과세만을 보여 준다', () => {
    const over: PolicySavingsOption = {
      ...APPLIED,
      contribution_rate: 0,
      preferred_applied: false,
      government_contribution: 0,
      preferred_note: null,
      notes: [
        '연 소득이 기여금 대상(총급여 6,000만 원 이하)을 넘어 정부 기여금 없이 이자 비과세만 받는 것으로 계산했어요.',
      ],
    };
    render(<PolicySavingsCompare option={over} />);

    expect(screen.getByRole('row', { name: /정부 기여금/ })).toHaveTextContent(
      '없음소득 기준 초과 · 비과세만',
    );
    expect(screen.getByText(/기여금 없이 이자 비과세만/)).toBeInTheDocument();
  });

  it('세후 소득으로는 총급여 기준을 알 수 없으면 기여금이 조건부라고 밝힌다', () => {
    const unsure: PolicySavingsOption = {
      ...APPLIED,
      contribution_rate: 6,
      preferred_applied: false,
      government_contribution: 1_080_000,
      preferred_note: null,
      contribution_condition: '총급여 6,000만 원 이하일 때 (세후 연 5,400만 원으로는 확인 필요)',
    };
    render(<PolicySavingsCompare option={unsure} />);

    expect(screen.getByRole('row', { name: /정부 기여금/ })).toHaveTextContent(
      '총급여 6,000만 원 이하일 때 (세후 연 5,400만 원으로는 확인 필요)',
    );
  });

  it('요약 카드에도 우대형 기여금이 포함됐다고 밝힌다', () => {
    render(<PolicyHighlight policy={APPLIED} />);
    const card = screen.getByText(/정부가 보태 주니/).closest('div')!;
    expect(
      within(card).getByText('중소기업 재직이라 우대형 기여금 216만 원 포함'),
    ).toBeInTheDocument();
  });
});
