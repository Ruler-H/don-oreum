import type { UserPlan } from '../api/types';
import { formatRate } from '../lib/format';

type Step = { id: string; label: string; detail: (plan: UserPlan) => string };

// 오름을 오르듯: 지출 점검 → 혜택 찾기 → 적금 시작 → 이번 달 계획
const STEPS: Step[] = [
  {
    id: 'spending',
    label: '지출 점검',
    detail: (plan) => `새는 돈 ${Math.min(plan.spending.leaks.length, 3)}곳`,
  },
  {
    id: 'benefits',
    label: '혜택 찾기',
    detail: (plan) => {
      const possible = plan.benefits.benefits.filter((b) => b.eligibility !== 'ineligible');
      return `해당될 수 있는 혜택 ${possible.length}개`;
    },
  },
  {
    id: 'savings',
    label: '적금 시작',
    detail: (plan) => {
      const pick = plan.products.candidates.find(
        (c) => c.product_code === plan.products.recommended_product_code,
      );
      return pick ? `${pick.bank_name} ${formatRate(pick.expected_rate)}` : '맞는 적금 없음';
    },
  },
  {
    id: 'plan',
    label: '이번 달 계획',
    detail: (plan) => `할 일 ${plan.plan.actions.length}가지`,
  },
];

type Props = { plan: UserPlan | null; loading: boolean };

export function OreumSteps({ plan, loading }: Props) {
  return (
    <nav className="steps" aria-label="오름 단계">
      <ol className="steps__list">
        {STEPS.map((step, i) => (
          <li key={step.id} className="steps__item" data-done={plan ? 'true' : 'false'}>
            <span className="steps__index num">{i + 1}</span>
            {plan ? (
              <a href={`#${step.id}`} className="steps__label">
                {step.label}
              </a>
            ) : (
              <span className="steps__label">{step.label}</span>
            )}
            <span className="steps__detail">
              {plan ? step.detail(plan) : loading ? '살펴보는 중' : ''}
            </span>
          </li>
        ))}
      </ol>
    </nav>
  );
}
