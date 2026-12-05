import type { CSSProperties } from 'react';
import type { PolicySavingsOption } from '../api/types';
import { formatRate, formatWon, productLabel } from '../lib/format';
import { CountUpWon } from './CountUp';
import { withJosa } from '../lib/josa';

type Props = { option: PolicySavingsOption };

/**
 * 정부 기여금 적금(청년미래적금)과 추천 적금을 같은 월 납입액·기간으로 비교한다.
 * 숫자는 모두 백엔드 계산값 (agents/policy_savings.py). 차액도 다시 계산하지 않는다.
 */
export function PolicySavingsCompare({ option }: Props) {
  const compare = productLabel(option.compare_bank_name, option.compare_product_name);
  const term = `${option.term_months}개월`;
  return (
    <div className="policy" aria-labelledby="policy-title">
      <h3 id="policy-title" className="subsection-title">
        정부가 보태 주는 {withJosa(option.name, '과')} 비교
      </h3>
      <p className="policy__extra">
        정부가 보태 주니 {withJosa(option.name, '이')}{' '}
        <span className="num">{formatWon(option.extra_amount)}</span> 더 많아요
      </p>
      <MaturityBars option={option} compare={compare} />
      <p className="muted num policy__basis">
        매달 {formatWon(option.monthly_deposit)}씩 {term} 넣을 때 (만기를 채운 경우)
      </p>
      {option.application_note && <p className="notice">{option.application_note}</p>}

      <table className="table policy__table">
        <thead>
          <tr>
            <th scope="col">
              <span className="visually-hidden">항목</span>
            </th>
            <th scope="col" className="policy__col">
              {option.name}
            </th>
            <th scope="col" className="policy__col">
              {compare}
            </th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <th scope="row">금리</th>
            <td className="num">{formatRate(option.base_rate)}</td>
            <td className="num">{formatRate(option.compare_rate)}</td>
          </tr>
          <tr>
            <th scope="row">이자</th>
            <td className="num">
              {formatWon(option.interest)}
              <span className="figures__sub">비과세</span>
            </td>
            <td className="num">
              {formatWon(option.compare_after_tax_interest)}
              <span className="figures__sub">세후 15.4%</span>
            </td>
          </tr>
          <tr>
            <th scope="row">정부 기여금</th>
            <td className="num">
              {option.contribution_rate > 0 ? (
                <>
                  {formatWon(option.government_contribution)}
                  <span className="figures__sub">
                    납입액의 {option.contribution_rate}%{option.preferred_applied && ' · 우대형'}
                  </span>
                  {option.contribution_condition && (
                    <span className="figures__sub policy__condition">
                      {option.contribution_condition}
                    </span>
                  )}
                </>
              ) : (
                <>
                  없음
                  {/* 기여금 대상 소득(총급여 6,000만 원)을 넘으면 비과세만 (근거는 아래 안내) */}
                  <span className="figures__sub">소득 기준 초과 · 비과세만</span>
                </>
              )}
            </td>
            <td className="num">없음</td>
          </tr>
          <tr aria-current="true">
            <th scope="row">{term} 뒤 받는 돈</th>
            <td className="num policy__total">{formatWon(option.maturity_amount)}</td>
            <td className="num">{formatWon(option.compare_maturity_amount)}</td>
          </tr>
        </tbody>
      </table>

      {option.preferred_applied && (
        <div className="policy__preferred">
          <p>
            중소기업 재직이라 우대형(기여금 {option.contribution_rate}%)으로 계산했어요. 정부 기여금{' '}
            <span className="num">{formatWon(option.government_contribution)}</span>
          </p>
          {option.preferred_note && <p className="muted">{option.preferred_note}</p>}
        </div>
      )}
      {option.preferred_extra_contribution != null && (
        <div className="policy__preferred">
          <p>
            회사가 중소기업이면 우대형(기여금 {option.preferred_contribution_rate}%)이라 기여금이{' '}
            <span className="num">{formatWon(option.preferred_extra_contribution)}</span> 더 붙어요
          </p>
          {option.preferred_note && <p className="muted">{option.preferred_note}</p>}
        </div>
      )}

      <ul className="policy__notes muted">
        {(option.notes ?? []).map((n) => (
          <li key={n}>{n}</li>
        ))}
      </ul>
      {option.source_url && (
        <a className="policy__source" href={option.source_url} target="_blank" rel="noreferrer">
          정책브리핑 발표 보기
        </a>
      )}
    </div>
  );
}

/**
 * 두 상품의 '36개월 뒤 받는 돈'을 나란히 막대로. 청년미래적금 막대 끝의 귤색 부분이 더 받는 돈이고,
 * 차이 금액은 두 막대 사이에 크게 쓴다 (막대 길이만 화면 비율, 금액은 백엔드 값).
 */
export function MaturityBars({
  option,
  compare,
  showDiff = true,
}: {
  option: PolicySavingsOption;
  compare: string;
  /** 막대 사이 차이 금액 (요약 카드처럼 위 문장에 이미 있으면 뺀다) */
  showDiff?: boolean;
}) {
  const top = Math.max(option.maturity_amount, option.compare_maturity_amount, 1);
  const base = Math.min(option.maturity_amount, option.compare_maturity_amount) / top;
  return (
    <div
      className="maturity"
      aria-label={`${option.term_months}개월 뒤 받는 돈 비교`}
      role="group"
      style={
        {
          '--policy': option.maturity_amount / top,
          '--compare': option.compare_maturity_amount / top,
          '--base': base,
        } as CSSProperties
      }
    >
      <div className="maturity__row maturity__row--policy">
        <p className="maturity__label">
          {option.name} <span className="num">{formatWon(option.maturity_amount)}</span>
        </p>
        <span className="maturity__bar" aria-hidden="true">
          <span className="maturity__extra" />
        </span>
      </div>
      {showDiff && (
        <p className="maturity__diff num">
          +<CountUpWon value={option.extra_amount} />
          <span className="maturity__diff-note">정부 기여금·비과세만큼 더</span>
        </p>
      )}
      <div className="maturity__row">
        <p className="maturity__label">
          {compare} <span className="num">{formatWon(option.compare_maturity_amount)}</span>
        </p>
        <span className="maturity__bar" aria-hidden="true" />
      </div>
    </div>
  );
}
