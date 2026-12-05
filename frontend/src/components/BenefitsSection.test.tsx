import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { Benefit, UserPlan } from '../api/types';
import fixture from '../test/fixtures/plan-u002.json';
import { BenefitsSection } from './BenefitsSection';

const PLAN = fixture as unknown as UserPlan;
const HOME = 'https://www.jeju.go.kr/jejusupport/index.htm';
const DETAIL =
  'https://www.youthcenter.go.kr/youthPolicy/ythPlcyTotalSearch/ythPlcyDetail/20260421005400212786';

function withBenefit(benefit: Partial<Benefit>) {
  const base = PLAN.benefits.benefits.find((b) => b.eligibility === 'eligible')!;
  return { ...PLAN.benefits, benefits: [{ ...base, ...benefit }] };
}

describe('BenefitsSection 링크', () => {
  it('온통청년 상세 공고를 먼저, 원본 신청 URL 은 신청 사이트로 함께 보여 준다', () => {
    render(<BenefitsSection benefits={withBenefit({ apply_url: HOME, detail_url: DETAIL })} />);

    expect(screen.getByRole('link', { name: '공고 자세히 보기 (온통청년)' })).toHaveAttribute(
      'href',
      DETAIL,
    );
    expect(screen.getByRole('link', { name: '신청 사이트' })).toHaveAttribute('href', HOME);
  });

  it('상세 링크가 없는 예전 결과는 신청 안내 보기 하나', () => {
    render(<BenefitsSection benefits={withBenefit({ apply_url: HOME, detail_url: null })} />);

    expect(screen.getByRole('link', { name: '신청 안내 보기' })).toHaveAttribute('href', HOME);
    expect(screen.queryByRole('link', { name: /온통청년/ })).toBeNull();
  });
});
