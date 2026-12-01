import type { CategorySpending, LocalCurrencySaving, SpendingAnalysis } from '../api/types';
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

      {spending.local_currency && <LocalCurrency saving={spending.local_currency} />}

      <h3 className="subsection-title">카테고리별 월평균</h3>
      <CategoryBars categories={spending.category_breakdown} />
    </section>
  );
}

/** 카테고리별 지출 가로 막대 (막대 길이는 가장 큰 카테고리 대비 비중, 숫자는 백엔드 값) */
function CategoryBars({ categories }: { categories: CategorySpending[] }) {
  const top = Math.max(...categories.map((c) => c.share), 0.01);
  return (
    <ul className="bars" aria-label="카테고리별 월평균 지출">
      {categories.map((c) => (
        <li key={c.category} className="bars__item">
          <p className="bars__head">
            <span>{c.category}</span>
            <span className="num">
              {formatWon(c.monthly_amount)} <span className="muted">{formatShare(c.share)}</span>
            </span>
          </p>
          <span
            className="bars__bar"
            style={{ inlineSize: `${Math.max(2, Math.round((c.share / top) * 100))}%` }}
            aria-hidden="true"
          />
        </li>
      ))}
    </ul>
  );
}

const SUBCATEGORY_LABEL: Record<string, string> = { 외식: '외식', 커피: '카페', 장보기: '장보기' };

/** 제주 지역화폐: 숫자는 백엔드 계산값 그대로 */
function LocalCurrency({ saving }: { saving: LocalCurrencySaving }) {
  return (
    <div className="local" aria-labelledby="local-title">
      <h3 id="local-title" className="subsection-title">
        제주 {saving.name}으로 결제하면
      </h3>
      <p className="local__saving num">매달 {formatWon(saving.monthly_saving)} 돌려받아요</p>
      <p>
        {saving.items
          .map(
            (i) =>
              `${SUBCATEGORY_LABEL[i.subcategory] ?? i.subcategory} ${formatWon(i.monthly_amount)}`,
          )
          .join(' · ')}{' '}
        <span className="muted">(월 {formatWon(saving.eligible_monthly_spending)})</span>의{' '}
        {Math.round(saving.reward_rate * 100)}%를 포인트로 적립
      </p>
      <p className="muted local__note">
        {saving.policy_note}. 적립은 연매출 10억 원 이하 가맹점 결제만 돼요.
      </p>
      {(saving.included_merchants?.length ?? 0) > 0 && (
        <p className="local__merchants">
          <span className="muted">넣은 곳</span> {saving.included_merchants!.join(', ')}
        </p>
      )}
      {(saving.excluded_merchants?.length ?? 0) > 0 && (
        <p className="local__merchants">
          <span className="muted">뺀 곳</span> {saving.excluded_merchants!.join(', ')}{' '}
          <span className="muted">
            (대형마트·프랜차이즈는 매출 기준을 넘거나 직영점일 수 있어요)
          </span>
        </p>
      )}
      <p className="muted local__note">근거: {saving.source}</p>
    </div>
  );
}
