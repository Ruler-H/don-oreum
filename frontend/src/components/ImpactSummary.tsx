import type { UserPlan } from '../api/types';
import { impactLines } from '../lib/impact';

type Props = { plan: UserPlan };

/**
 * '돈오름이 찾아 준 것': 흩어져 있는 결과를 한 카드에 모은다 (새는 돈·탐나는전·혜택·정책 적금·대출).
 * 숫자는 모두 백엔드 값을 고르기만 한다 (새로 계산하지 않는다). 해당하는 줄만 보여 준다.
 */
export function ImpactSummary({ plan }: Props) {
  const lines = impactLines(plan);
  if (lines.length === 0) return null;
  return (
    <section className="impact" aria-labelledby="impact-title">
      <h2 id="impact-title" className="impact__title">
        돈오름이 찾아 준 것
      </h2>
      <ul className="impact__list">
        {lines.map((line) => (
          <li key={line.key} className="impact__item">
            <a href={line.href} className="impact__link">
              <span className="impact__label">{line.label}</span>
              <span className="impact__value num">{line.value}</span>
              {line.note && <span className="impact__note">{line.note}</span>}
            </a>
          </li>
        ))}
      </ul>
      <p className="impact__foot">모두 예상 금액이에요. 근거는 아래 각 단계에 있어요.</p>
    </section>
  );
}
