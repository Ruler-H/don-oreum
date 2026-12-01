import type { Benefit, BenefitSearchResult } from '../api/types';
import { formatWon } from '../lib/format';

const GROUPS: { eligibility: Benefit['eligibility']; title: string }[] = [
  { eligibility: 'eligible', title: '받을 수 있어요' },
  { eligibility: 'needs_check', title: '확인이 필요해요' },
  { eligibility: 'ineligible', title: '해당하지 않아요' },
];

type Props = { benefits: BenefitSearchResult; title?: string };

export function BenefitsSection({ benefits, title = '2. 혜택 찾기' }: Props) {
  return (
    <section id="benefits" className="section" aria-labelledby="benefits-title">
      <h2 id="benefits-title" className="section-title">
        {title}
      </h2>
      {benefits.benefits.length === 0 && <p className="muted">찾은 청년 정책이 없어요.</p>}
      {GROUPS.map(({ eligibility, title }) => {
        const items = benefits.benefits.filter((b) => b.eligibility === eligibility);
        if (items.length === 0) return null;
        return (
          <div key={eligibility} className="benefits__group" data-eligibility={eligibility}>
            <h3 className="subsection-title">
              {title} <span className="muted num">{items.length}</span>
            </h3>
            <ul className="benefits__list">
              {items.map((b) => (
                <li key={b.benefit_id} className="benefits__item">
                  <p className="benefits__head">
                    <span>{b.name}</span>
                    {/* 해당 없음은 받을 수 없으니 금액을 보이지 않는다 */}
                    {b.estimated_monthly_value > 0 && b.eligibility !== 'ineligible' && (
                      <span className="num">
                        {b.eligibility === 'eligible' ? '' : '자격 충족 시 '}월{' '}
                        {formatWon(b.estimated_monthly_value)}
                      </span>
                    )}
                  </p>
                  <p className="muted">{b.provider}</p>
                  {(b.unmet_conditions ?? []).length > 0 && (
                    <ul className="benefits__unmet">
                      {(b.unmet_conditions ?? []).map((c) => (
                        <li key={c}>{c}</li>
                      ))}
                    </ul>
                  )}
                  {b.apply_url && (
                    <a href={b.apply_url} target="_blank" rel="noreferrer">
                      신청 안내 보기
                    </a>
                  )}
                </li>
              ))}
            </ul>
          </div>
        );
      })}
    </section>
  );
}
