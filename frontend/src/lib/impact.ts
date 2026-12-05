import type { UserPlan } from '../api/types';
import { formatWon } from './format';

export type ImpactLine = { key: string; label: string; value: string; note?: string; href: string };

/**
 * '돈오름이 찾아 준 것'의 줄: 흩어진 결과(새는 돈·탐나는전·실천 합계·혜택·정책 적금·대출)에서
 * 백엔드 값을 고르기만 한다 (새로 계산하지 않는다). 해당하는 줄만.
 */
export function impactLines({ spending, benefits, products, plan }: UserPlan): ImpactLine[] {
  const lines: ImpactLine[] = [];
  const reducible = products.deposit_basis?.reducible ?? 0;
  if (reducible > 0) {
    lines.push({
      key: 'cut',
      label: spending.transactions_known ? '새는 돈 줄이기' : '줄여 볼 지출',
      value: `월 ${formatWon(reducible)}`,
      href: '#spending',
    });
  }
  const local = spending.local_currency?.monthly_saving ?? 0;
  if (local > 0) {
    lines.push({
      key: 'local',
      label: '탐나는전으로 돌려받기',
      value: `월 ${formatWon(local)}`,
      href: '#spending',
    });
  }
  if ((plan.monthly_gain ?? 0) > 0) {
    lines.push({
      key: 'gain',
      label: '이번 달 할 일을 실천하면',
      value: `매달 ${formatWon(plan.monthly_gain!)}`,
      note: '아끼거나 돌려받아요',
      href: '#plan',
    });
  }
  const eligible = benefits.benefits.filter((b) => b.eligibility === 'eligible');
  const support = eligible.filter((b) => b.benefit_type !== 'loan');
  const loans = eligible.length - support.length;
  if (eligible.length > 0) {
    lines.push({
      key: 'benefits',
      label: '받을 수 있는 혜택',
      value: [support.length ? `${support.length}개` : '', loans ? `대출·보증 ${loans}개` : '']
        .filter(Boolean)
        .join(' · '),
      note: support
        .slice(0, 2)
        .map((b) => b.name)
        .join(', '),
      href: '#benefits',
    });
  }
  const policy = products.policy_option;
  if (policy && policy.extra_amount > 0) {
    lines.push({
      key: 'policy',
      label: `${policy.name}을 고르면`,
      value: `${formatWon(policy.extra_amount)} 더`,
      note: [
        `일반 적금과 같은 조건, ${policy.term_months}개월`,
        policy.open_now ? '' : '다음 모집 때',
        policy.contribution_condition ? `기여금은 ${policy.contribution_condition}` : '',
      ]
        .filter(Boolean)
        .join(' · '),
      href: '#savings',
    });
  }
  const loan = plan.loan_option;
  if (loan) {
    lines.push({
      key: 'loan',
      label: `${loan.name}을 쓰면`,
      value: `직접 모을 돈 ${formatWon(loan.own_amount)}`,
      note: `보증금 중 ${formatWon(loan.loan_amount)}은 대출`,
      href: '#plan',
    });
  }
  return lines;
}
