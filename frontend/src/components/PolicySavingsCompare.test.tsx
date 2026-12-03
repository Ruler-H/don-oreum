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
  preferred_note: '입력한 회사 규모(중소기업)와 소득으로 우대형 기여금을 계산했어요.',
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

  it('요약 카드에도 우대형 기여금이 포함됐다고 밝힌다', () => {
    render(<PolicyHighlight policy={APPLIED} />);
    const card = screen.getByText(/정부가 보태 주니/).closest('div')!;
    expect(
      within(card).getByText('중소기업 재직이라 우대형 기여금 216만 원 포함'),
    ).toBeInTheDocument();
  });
});
