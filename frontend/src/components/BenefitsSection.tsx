import type { Benefit, BenefitSearchResult } from '../api/types';
import { formatDay, formatWon } from '../lib/format';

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

// 묶음 제목 앞 상태 표시 (색은 App.css 의 상태 색)
const MARK: Record<Group, string> = {
  eligible: '✓',
  waiting: '…',
  loan: '₩',
  needs_check: '?',
  ineligible: '×',
};

type Props = { benefits: BenefitSearchResult; title?: string };

export function BenefitsSection({ benefits, title = '2. 혜택 찾기' }: Props) {
  return (
    <section id="benefits" className="section" aria-labelledby="benefits-title">
      <h2 id="benefits-title" className="section-title">
        {title}
      </h2>
      {benefits.collected_at && benefits.benefits.length > 0 && (
        <p className="source-line">
          <span className="badge badge--source">
            온통청년 정책 정보 {formatDay(benefits.collected_at)} 수집
          </span>
        </p>
      )}
      {benefits.benefits.length === 0 && <p className="muted">찾은 청년 정책이 없어요.</p>}
      {benefits.income_basis && <p className="info-box">{benefits.income_basis}</p>}
      {GROUPS.map(({ group, title, note }) => {
        const items = benefits.benefits.filter((b) => groupOf(b) === group);
        if (items.length === 0) return null;
        const heading = (
          <h3 className="subsection-title benefits__title">
            <span className="benefits__mark" aria-hidden="true">
              {MARK[group]}
            </span>
            {title} <span className="muted num">{items.length}</span>
          </h3>
        );
        const list = (
          <ul className="benefits__list">
            {items.map((b) => (
              <BenefitItem key={b.benefit_id} benefit={b} group={group} />
            ))}
          </ul>
        );
        // 해당하지 않는 혜택은 기본으로 접고 개수만 (화면이 짧아진다)
        if (group === 'ineligible') {
          return (
            <details key={group} className="benefits__group" data-eligibility={group}>
              <summary>{heading}</summary>
              {list}
            </details>
          );
        }
        return (
          <div key={group} className="benefits__group" data-eligibility={group}>
            {heading}
            {note && <p className="muted benefits__note">{note}</p>}
            {list}
          </div>
        );
      })}
    </section>
  );
}

function BenefitItem({ benefit: b, group }: { benefit: Benefit; group: Group }) {
  return (
    <li className="benefits__item">
      <p className="benefits__head">
        <span>
          {b.name}
          {b.benefit_type === 'loan' && group !== 'loan' && (
            <span className="badge">대출·보증</span>
          )}
        </span>
        {/* 해당 없음은 받을 수 없으니 금액을 보이지 않는다. 금액은 오른쪽 위에 크게 */}
        {b.estimated_monthly_value > 0 && b.eligibility !== 'ineligible' && (
          <span className="benefits__amount num">
            {b.eligibility === 'eligible' ? '' : <small>자격 충족 시 </small>}월{' '}
            {formatWon(b.estimated_monthly_value)}
          </span>
        )}
      </p>
      <p className="muted">
        {b.provider}
        {b.source_updated_at && (
          <span className="badge badge--source">
            온통청년 {formatDay(b.source_updated_at)} 수정
          </span>
        )}
      </p>
      {b.application_note && <p className="benefits__closed">{b.application_note}</p>}
      {(b.unmet_conditions ?? []).length > 0 && (
        <ul className="benefits__unmet">
          {(b.unmet_conditions ?? []).map((c) => (
            <li key={c}>{c}</li>
          ))}
        </ul>
      )}
      {/* 온통청년 상세는 정책번호로 만든 그 사업 공고. 원본 신청 URL 은 기관 메인 페이지일 때가 많다 */}
      {(b.detail_url || b.apply_url) && (
        <p className="benefits__links">
          {b.detail_url && (
            <a href={b.detail_url} target="_blank" rel="noreferrer">
              공고 자세히 보기 (온통청년)
            </a>
          )}
          {b.apply_url && (
            <a href={b.apply_url} target="_blank" rel="noreferrer">
              {b.detail_url ? '신청 사이트' : '신청 안내 보기'}
            </a>
          )}
        </p>
      )}
    </li>
  );
}
