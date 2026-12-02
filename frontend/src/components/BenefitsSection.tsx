import type { Benefit, BenefitSearchResult } from '../api/types';
import { formatWon } from '../lib/format';

type Group = 'eligible' | 'waiting' | 'loan' | 'needs_check' | 'ineligible';

const GROUPS: { group: Group; title: string; note?: string }[] = [
  { group: 'eligible', title: '받을 수 있어요' },
  {
    group: 'waiting',
    title: '자격 맞음 · 다음 모집 대기',
    note: '자격은 맞지만 지금은 신청 기간이 아니에요. 다음 모집 때 신청할 수 있어요.',
  },
  {
    group: 'loan',
    title: '신청할 수 있는 대출·보증',
    note: '신청 자격은 맞아 보여요. 대출·보증은 금융기관 심사를 거쳐 결정돼요.',
  },
  { group: 'needs_check', title: '확인이 필요해요' },
  { group: 'ineligible', title: '해당하지 않아요' },
];

/**
 * 자격이 맞아도 지금 신청할 수 없으면(모집 마감, application_note) '다음 모집 대기',
 * 대출·보증은 심사가 있어 '받을 수 있어요'와 나눠 보여 준다
 */
function groupOf(b: Benefit): Group {
  if (b.eligibility === 'eligible' && b.application_note) return 'waiting';
  if (b.eligibility === 'eligible' && b.benefit_type === 'loan') return 'loan';
  return b.eligibility;
}

type Props = { benefits: BenefitSearchResult; title?: string };

export function BenefitsSection({ benefits, title = '2. 혜택 찾기' }: Props) {
  return (
    <section id="benefits" className="section" aria-labelledby="benefits-title">
      <h2 id="benefits-title" className="section-title">
        {title}
      </h2>
      {benefits.benefits.length === 0 && <p className="muted">찾은 청년 정책이 없어요.</p>}
      {benefits.income_basis && <p className="muted benefits__basis">{benefits.income_basis}</p>}
      {GROUPS.map(({ group, title, note }) => {
        const items = benefits.benefits.filter((b) => groupOf(b) === group);
        if (items.length === 0) return null;
        return (
          <div key={group} className="benefits__group" data-eligibility={group}>
            <h3 className="subsection-title">
              {title} <span className="muted num">{items.length}</span>
            </h3>
            {note && <p className="muted benefits__note">{note}</p>}
            <ul className="benefits__list">
              {items.map((b) => (
                <li key={b.benefit_id} className="benefits__item">
                  <p className="benefits__head">
                    <span>
                      {b.name}
                      {b.benefit_type === 'loan' && group !== 'loan' && (
                        <span className="badge">대출·보증</span>
                      )}
                    </span>
                    {/* 해당 없음은 받을 수 없으니 금액을 보이지 않는다 */}
                    {b.estimated_monthly_value > 0 && b.eligibility !== 'ineligible' && (
                      <span className="num">
                        {b.eligibility === 'eligible' ? '' : '자격 충족 시 '}월{' '}
                        {formatWon(b.estimated_monthly_value)}
                      </span>
                    )}
                  </p>
                  <p className="muted">{b.provider}</p>
                  {b.application_note && <p className="benefits__closed">{b.application_note}</p>}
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
