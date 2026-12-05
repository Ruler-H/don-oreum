import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { UserPlan } from '../api/types';
import fixture from '../test/fixtures/plan-u002.json';
import { SavingsSection } from './SavingsSection';

const PLAN = fixture as unknown as UserPlan;

describe('SavingsSection 금리 기준', () => {
  it('추천 카드와 비교한 적금에 금감원 공시월을 보여 준다', () => {
    const products = {
      ...PLAN.products,
      candidates: PLAN.products.candidates.map((c) => ({ ...c, disclosure_month: '202611' })),
    };
    render(<SavingsSection products={products} />);

    expect(screen.getAllByText('금감원 공시 2026년 11월 기준')).toHaveLength(2);
  });

  it('공시월이 없는 예전 결과는 배지를 생략한다', () => {
    const products = {
      ...PLAN.products,
      candidates: PLAN.products.candidates.map((c) => ({ ...c, disclosure_month: null })),
    };
    render(<SavingsSection products={products} />);

    expect(screen.queryByText(/금감원 공시/)).toBeNull();
  });
});
