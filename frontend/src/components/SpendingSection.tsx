import type { SpendingAnalysis } from '../api/types';
import { formatCount, formatShare, formatWon } from '../lib/format';

type Props = { spending: SpendingAnalysis };

export function SpendingSection({ spending }: Props) {
  const top = spending.leaks.slice(0, 3);
  return (
    <section id="spending" className="section" aria-labelledby="spending-title">
      <h2 id="spending-title" className="section-title">
        1. 지출 점검
      </h2>
      <p className="lead">{spending.summary}</p>

      <dl className="figures">
        <div>
          <dt>월 수입</dt>
          <dd className="num">{formatWon(spending.monthly_income)}</dd>
        </div>
        <div>
          <dt>월 지출</dt>
          <dd className="num">{formatWon(spending.monthly_spending)}</dd>
        </div>
        <div>
          <dt>저축 여력</dt>
          <dd className="num">{formatWon(spending.savings_capacity)}</dd>
        </div>
      </dl>

      <h3 className="subsection-title">새는 돈 TOP {top.length}</h3>
      <ol className="leaks">
        {top.map((leak) => (
          <li
            key={`${leak.leak_type}-${leak.subcategory ?? leak.category}`}
            className="leaks__item"
          >
            <p className="leaks__head">
              <span>
                {leak.subcategory ?? leak.category}{' '}
                <span className="muted num">월 {formatCount(leak.monthly_count)}</span>
              </span>
              <span className="num">{formatWon(leak.monthly_amount)}</span>
            </p>
            <p>{leak.reason}</p>
            {leak.tip && <p className="leaks__tip">{leak.tip}</p>}
            <p className="leaks__saving num">줄이면 매달 {formatWon(leak.reducible_amount)}</p>
          </li>
        ))}
      </ol>

      <h3 className="subsection-title">카테고리별 월평균</h3>
      <table className="table">
        <tbody>
          {spending.category_breakdown.map((c) => (
            <tr key={c.category}>
              <th scope="row">{c.category}</th>
              <td className="num">{formatWon(c.monthly_amount)}</td>
              <td className="num muted">{formatShare(c.share)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
