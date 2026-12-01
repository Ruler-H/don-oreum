import type { SavingsPlan } from '../api/types';
import { formatWon } from '../lib/format';

const ACTION_LABEL: Record<SavingsPlan['actions'][number]['action_type'], string> = {
  open_product: '적금',
  apply_benefit: '혜택',
  cut_spending: '지출',
  use_local_currency: '탐나는전',
};

type Props = { plan: SavingsPlan };

export function PlanSection({ plan }: Props) {
  return (
    <section id="plan" className="section" aria-labelledby="plan-title">
      <h2 id="plan-title" className="section-title">
        4. 이번 달 계획
      </h2>
      <p className="lead">{plan.summary}</p>

      <dl className="figures figures--four">
        <div>
          <dt>목표</dt>
          <dd className="num">
            {formatWon(plan.goal.target_amount)}
            <span className="figures__sub">{plan.goal.months}개월</span>
          </dd>
        </div>
        <div>
          <dt>매달 모을 돈</dt>
          <dd className="num">{formatWon(plan.monthly_saving_target)}</dd>
        </div>
        <div>
          <dt>{plan.goal.months}개월 뒤 예상</dt>
          <dd className="num">{formatWon(plan.projected_amount)}</dd>
        </div>
        <div>
          <dt>목표 금액까지</dt>
          <dd className="num">
            {plan.achieves_goal
              ? '기간 안에 달성'
              : plan.months_to_goal
                ? `총 ${plan.months_to_goal}개월`
                : '10년 넘게'}
          </dd>
        </div>
      </dl>

      <ol className="actions">
        {plan.actions.map((a) => (
          <li key={a.order} className="actions__item" data-type={a.action_type}>
            <p className="actions__head">
              <span className="actions__type">{ACTION_LABEL[a.action_type]}</span>
              <span className="actions__title">{a.title}</span>
            </p>
            <p>{a.detail}</p>
            {a.monthly_impact > 0 && (
              <p className="muted num">
                {a.conditional ? '자격 충족 시 ' : ''}매달 {formatWon(a.monthly_impact)}
              </p>
            )}
          </li>
        ))}
      </ol>
    </section>
  );
}
