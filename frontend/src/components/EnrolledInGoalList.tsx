import type { QuickPlan } from '../api/types';
import { formatWon } from '../lib/format';

type Props = { quick: Pick<QuickPlan, 'enrolled_in_goal' | 'goal_amount' | 'goal'> };

/**
 * 목표에 포함한 가입 중 적금: 목표 시점에 얼마가 쌓여 있는지와 계산 방법.
 * 숫자는 모두 백엔드 계산값 (agents.enrolled). 원래 목표와 새로 모을 돈도 백엔드 값.
 */
export function EnrolledInGoalList({ quick }: Props) {
  const items = quick.enrolled_in_goal ?? [];
  if (items.length === 0) return null;
  return (
    <section className="in-goal" aria-labelledby="in-goal-title">
      <h3 id="in-goal-title" className="subsection-title">
        목표에 넣은 가입 중 적금
      </h3>
      <p className="num">
        목표 {formatWon(quick.goal_amount)} 중 아래 적금이 목표 시점에 쌓여 있을 돈을 빼고, 새로
        모을 돈 <strong>{formatWon(quick.goal.target_amount)}</strong>으로 계산했어요.
      </p>
      <ul className="in-goal__list">
        {items.map((item) => (
          <li key={item.name} className="in-goal__item">
            <p className="in-goal__head">
              <span>
                {item.name}{' '}
                <span className="muted num">
                  월 {formatWon(item.monthly_amount)} · {item.paid_months}개월
                </span>
              </span>
              <span className="in-goal__amount num">{formatWon(item.amount)}</span>
            </p>
            {item.matured && (item.interest > 0 || item.contribution > 0) && (
              <p className="muted num">
                원금 {formatWon(item.principal)} + 이자 {formatWon(item.interest)} + 정부 기여금{' '}
                {formatWon(item.contribution)}
              </p>
            )}
            <p className="in-goal__note">{item.note}</p>
          </li>
        ))}
      </ul>
    </section>
  );
}
