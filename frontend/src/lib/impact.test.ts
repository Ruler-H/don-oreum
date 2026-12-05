import { describe, expect, it } from 'vitest';
import type { UserPlan } from '../api/types';
import fixture from '../test/fixtures/plan-u002.json';
import { impactLines } from './impact';

const EUNBYEOL = fixture as unknown as UserPlan;

describe('impactLines', () => {
  it('은별: 결과에 흩어진 백엔드 값을 그대로 모은다', () => {
    const lines = Object.fromEntries(impactLines(EUNBYEOL).map((l) => [l.key, l]));

    expect(Object.keys(lines)).toEqual(['cut', 'local', 'gain', 'benefits', 'policy', 'loan']);
    expect(lines.cut.value).toBe('월 8만 7,000원');
    expect(lines.local.value).toBe('월 1만 1,692원');
    expect(lines.gain.value).toBe('매달 9만 8,692원');
    // 대출·보증은 혜택 개수와 나눠 센다
    expect(lines.benefits.value).toBe('1개 · 대출·보증 2개');
    expect(lines.policy.value).toBe('237만 3,670원 더');
    expect(lines.policy.note).toContain('다음 모집 때');
    expect(lines.loan.value).toBe('직접 모을 돈 600만 원');
    expect(lines.loan.note).toBe('보증금 중 2,400만 원은 대출');
  });

  it('해당하지 않는 줄은 뺀다 (지출 정보 없음·정책 적금·대출 없음)', () => {
    const plain: UserPlan = {
      ...EUNBYEOL,
      spending: { ...EUNBYEOL.spending, local_currency: null },
      products: {
        ...EUNBYEOL.products,
        policy_option: null,
        deposit_basis: { ...EUNBYEOL.products.deposit_basis!, reducible: 0 },
      },
      plan: { ...EUNBYEOL.plan, loan_option: null, monthly_gain: 0 },
    };

    expect(impactLines(plain).map((l) => l.key)).toEqual(['benefits']);
  });
});
