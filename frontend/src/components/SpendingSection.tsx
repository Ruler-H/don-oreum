import type { CategorySpending, Leak, LocalCurrencySaving, SpendingAnalysis } from '../api/types';
import type { CSSProperties } from 'react';
import { formatCount, formatShare, formatWon } from '../lib/format';
import { LeakIcon } from './LeakIcon';
import { CountUpWon } from './CountUp';
import { withJosa } from '../lib/josa';

type Props = { spending: SpendingAnalysis };

// 금액이 작아 TOP 3 밖이어도 따로 보여 주는 패턴 (구독 정리, 제주-육지 항공권)
const PATTERN_TYPES: Leak['leak_type'][] = ['subscription', 'transport'];

export function SpendingSection({ spending }: Props) {
  const top = spending.leaks.slice(0, 3);
  const patterns = spending.leaks.slice(3).filter((l) => PATTERN_TYPES.includes(l.leak_type));
  return (
    <section id="spending" className="section" aria-labelledby="spending-title">
      <h2 id="spending-title" className="section-title">
        1. 지출 점검
      </h2>
      <p className="lead">{spending.summary}</p>

      <dl className="figures">
        <div>
          <dt>월 수입</dt>
          <dd className="num">
            <CountUpWon value={spending.monthly_income} />
          </dd>
        </div>
        <div>
          <dt>월 지출</dt>
          <dd className="num">
            <CountUpWon value={spending.monthly_spending} />
          </dd>
        </div>
        <div>
          <dt>{spending.capacity_assumption ? '저축 여력 (가정)' : '저축 여력'}</dt>
          <dd className="num">
            <CountUpWon value={spending.savings_capacity} />
          </dd>
        </div>
      </dl>
      <IncomeSplit spending={spending} />

      {top.length > 0 ? (
        <>
          <h3 className="subsection-title">
            {/* 항목별 입력은 거래가 없어 '새는 돈'이 아니라 목표를 위해 줄여 볼 항목 */}
            {spending.transactions_known ? `새는 돈 TOP ${top.length}` : '목표를 위해 줄여 볼 지출'}
          </h3>
          <ol className="leaks">
            {top.map((leak) => (
              <LeakItem key={leakKey(leak)} leak={leak} />
            ))}
          </ol>
        </>
      ) : (
        <p className="leaks__none">
          {spending.transactions_known
            ? '이 기간 거래에서는 눈에 띄게 새는 돈을 찾지 못했어요.'
            : `${spending.capacity_assumption ? '지출 정보가 없어' : '항목별 지출만 넣어'} 새는 돈은 찾지 않았어요. 거래 내역 파일을 올리면 심야 배달·잦은 소액 결제·겹치는 구독을 찾아 드려요.`}
        </p>
      )}

      {patterns.length > 0 && (
        <>
          <h3 className="subsection-title">금액은 작아도 눈여겨볼 지출</h3>
          <ul className="leaks" aria-label="눈여겨볼 지출">
            {patterns.map((leak) => (
              <LeakItem key={leakKey(leak)} leak={leak} />
            ))}
          </ul>
        </>
      )}

      {spending.local_currency && <LocalCurrency saving={spending.local_currency} />}

      <h3 className="subsection-title">카테고리별 월평균</h3>
      <CategoryBars
        categories={spending.category_breakdown}
        leaking={new Set([...top, ...patterns].map((l) => l.category))}
        tag={spending.transactions_known ? '새는 돈' : '줄일 곳'}
      />
    </section>
  );
}

function leakKey(leak: Leak): string {
  return `${leak.leak_type}-${leak.title || leak.subcategory || leak.category}`;
}

/** 횟수 라벨. 구독은 횟수가 아니라 서비스 수(제목의 'N개')라 '월 4회' 대신 결제 방식을 쓴다 */
function frequencyLabel(leak: Leak): string {
  if (leak.leak_type === 'subscription') return '매달 자동 결제';
  if (leak.monthly_count === 0) return '입력한 한 달 지출'; // 항목별 입력 (횟수를 모른다)
  return `월 ${formatCount(leak.monthly_count)}`;
}

function LeakItem({ leak }: { leak: Leak }) {
  return (
    <li className="leaks__item">
      <LeakIcon leak={leak} />
      <div className="leaks__body">
        <p className="leaks__head">
          <span className="leaks__title">
            {leak.title || leak.subcategory || leak.category}{' '}
            <span className="muted num">{frequencyLabel(leak)}</span>
          </span>
          <span className="leaks__amount num">{formatWon(leak.monthly_amount)}</span>
        </p>
        <p>{leak.reason}</p>
        {leak.tip && <p className="leaks__tip">{leak.tip}</p>}
        <p className="leaks__saving num">줄이면 매달 {formatWon(leak.reducible_amount)}</p>
      </div>
    </li>
  );
}

/**
 * 수입 한 줄을 지출과 저축 여력으로 나눈 가로 막대 (길이는 백엔드 금액의 비율).
 * 지출이 수입보다 많으면(여력 음수) 지출만 꽉 채운다.
 */
function IncomeSplit({ spending }: { spending: SpendingAnalysis }) {
  const income = Math.max(1, spending.monthly_income);
  const spent = Math.min(1, spending.monthly_spending / income);
  return (
    <div className="split" aria-hidden="true">
      <span className="split__spent" style={{ '--share': spent } as CSSProperties} />
      {spending.savings_capacity > 0 && (
        <span className="split__left" style={{ '--share': 1 - spent } as CSSProperties} />
      )}
      <p className="split__legend">
        <span className="split__key split__key--spent">지출</span>
        <span className="split__key split__key--left">저축 여력</span>
      </p>
    </div>
  );
}

/** 카테고리별 지출 가로 막대 (막대 길이는 가장 큰 카테고리 대비 비중, 숫자는 백엔드 값) */
function CategoryBars({
  categories,
  leaking,
  tag,
}: {
  categories: CategorySpending[];
  leaking: Set<string>;
  /** 거래 내역에서 찾은 새는 돈이면 '새는 돈', 항목별 입력에서 줄여 볼 항목이면 '줄일 곳' */
  tag: string;
}) {
  const top = Math.max(...categories.map((c) => c.share), 0.01);
  return (
    <ul className="bars" aria-label="카테고리별 월평균 지출">
      {categories.map((c, i) => (
        <li
          key={c.category}
          className="bars__item"
          data-leak={leaking.has(c.category)}
          // 막대가 위에서부터 차례로 차오른다
          style={{ '--step': i } as CSSProperties}
        >
          <p className="bars__head">
            <span>
              {c.category}
              {leaking.has(c.category) && <span className="bars__leak">{tag}</span>}
            </span>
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

const SUBCATEGORY_LABEL: Record<string, string> = {
  외식: '외식',
  커피: '카페',
  장보기: '장보기',
  식비: '식비',
  카페: '카페',
};

/** 제주 지역화폐: 숫자는 백엔드 계산값 그대로 */
function LocalCurrency({ saving }: { saving: LocalCurrencySaving }) {
  return (
    <div className="local" aria-labelledby="local-title">
      <p className="local__tag">제주 지역화폐</p>
      <h3 id="local-title" className="subsection-title">
        제주 {withJosa(saving.name, '으로')} 결제하면
      </h3>
      <p className="local__saving num">
        {saving.estimated ? '최대 ' : ''}매달 {formatWon(saving.monthly_saving)} 돌려받아요
      </p>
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
        {saving.estimated &&
          ' 입력한 식비·카페를 모두 동네 가맹점에서 결제할 때의 최대치예요 (배달·대형마트·프랜차이즈는 적립이 안 돼요).'}
        {/* 같은 카페 결제를 '줄이기'와 '적립'으로 두 번 세지 않게 (금액은 백엔드 값) */}
        {saving.reduced_by_cuts > 0 &&
          ` 위에서 줄이자고 한 지출과 겹치는 월 ${formatWon(saving.reduced_by_cuts)}은 빼고 계산했어요.`}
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
      <details className="local__more">
        <summary>근거 기사 보기</summary>
        <p className="muted local__note">근거: {saving.source}</p>
        {(saving.source_links?.length ?? 0) > 0 && (
          <ul className="local__sources" aria-label="탐나는전 정책 근거">
            {saving.source_links!.map((link) => (
              <li key={link.url}>
                <a href={link.url} target="_blank" rel="noreferrer">
                  {link.title}
                </a>{' '}
                <span className="muted num">{link.date}</span>
              </li>
            ))}
          </ul>
        )}
      </details>
    </div>
  );
}
