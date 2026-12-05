import type { DepositBasis, ProductCandidate, ProductComparison } from '../api/types';
import { disclosureLabel, formatRate, formatWon, productLabel, productOnly } from '../lib/format';
import { PolicySavingsCompare } from './PolicySavingsCompare';
import { CountUpWon } from './CountUp';

type Props = {
  products: ProductComparison;
  title?: string;
  /** 줄이는 대상: 거래 내역이 있으면 '새는 돈', 항목별 입력이면 '지출' */
  cut?: string;
};

type Condition = NonNullable<ProductCandidate['preferential_conditions']>[number];

/** 우대 조건 상태: 지금 그대로 충족 / 계좌·카드를 옮기면 충족 / 미충족 / 확인 필요 */
function conditionStatus(c: Condition): { mark: string; label: string; state: string } {
  if (c.achievable === true && c.requires_switch) {
    return { mark: '△', label: '옮기면 충족', state: 'switch' };
  }
  if (c.achievable === true) return { mark: '✓', label: '충족', state: 'true' };
  if (c.achievable === false) return { mark: '×', label: '미충족', state: 'false' };
  return { mark: '?', label: '확인 필요', state: 'null' };
}

export function SavingsSection({ products, title = '3. 적금 시작', cut = '새는 돈' }: Props) {
  const recommended = products.candidates.find(
    (c) => c.product_code === products.recommended_product_code,
  );
  // 금리의 기준 (조회는 늘 최신 공시월 하나라 비교한 적금이 모두 같다)
  const disclosure = disclosureLabel(
    recommended?.disclosure_month ?? products.candidates[0]?.disclosure_month,
  );
  return (
    <section id="savings" className="section" aria-labelledby="savings-title">
      <h2 id="savings-title" className="section-title">
        {title}
      </h2>
      <p className="lead">
        {products.recommendation_reason ||
          (products.candidates.length === 0 ? '지금은 적금 상품을 불러오지 못했어요.' : '')}
      </p>

      {recommended && (
        <div className="savings__pick">
          <p className="muted">
            매달 {formatWon(products.monthly_deposit)} · {products.term_months}
            개월
          </p>
          {products.deposit_basis && <DepositBasisNote basis={products.deposit_basis} cut={cut} />}
          <p className="savings__name">
            {productLabel(recommended.bank_name, recommended.product_name)}
          </p>
          {disclosure && (
            <p className="source-line">
              <span className="badge badge--source">{disclosure}</span>
            </p>
          )}
          <p className="savings__maturity-label">
            <span className="num">{recommended.save_term_months}</span>개월 뒤 만기에 받는 돈
          </p>
          <p className="savings__maturity num">
            <CountUpWon value={recommended.expected_maturity_amount} />
          </p>
          <p className="muted num">
            내가 받을 금리 {formatRate(recommended.expected_rate)} (최고{' '}
            {formatRate(recommended.max_rate)})
            {recommended.max_monthly_limit
              ? ` · 월 한도 ${formatWon(recommended.max_monthly_limit)}`
              : ''}
          </p>
          <ul className="conditions">
            {(recommended.preferential_conditions ?? []).map((c, i) => {
              const status = conditionStatus(c);
              return (
                <li key={`${c.text}-${i}`} data-achievable={status.state}>
                  <span className="conditions__mark" aria-hidden="true">
                    {status.mark}
                  </span>
                  <span>
                    {c.text}
                    {c.rate_bonus != null && <span className="num"> +{c.rate_bonus}%p</span>}
                    <span className="conditions__status">{status.label}</span>
                    {c.requires_switch && c.note && (
                      <span className="conditions__note muted">{c.note}</span>
                    )}
                  </span>
                </li>
              );
            })}
          </ul>
          {(recommended.preferential_conditions ?? []).some(
            (c) => c.achievable === true && c.requires_switch,
          ) && (
            <p className="muted savings__switch-note">
              내가 받을 금리에는 급여 계좌·카드를 이 은행으로 옮기는 조건이 들어 있어요.
            </p>
          )}
        </div>
      )}

      {products.policy_option && <PolicySavingsCompare option={products.policy_option} />}

      {products.candidates.length > 0 && (
        <>
          <h3 className="subsection-title">
            비교한 적금
            {disclosure && <span className="badge badge--source">{disclosure}</span>}
          </h3>
          {/* 모바일에서 읽기 편하게 표 대신 카드 목록. 추천 상품은 강조 */}
          <ul className="offers" aria-label="비교한 적금">
            {/* 큰 화면에서만 보이는 표 머리글 (모바일은 카드마다 라벨) */}
            <li className="offers__header" aria-hidden="true">
              <span>상품</span>
              <span>내 금리</span>
              <span>만기 수령액</span>
            </li>
            {products.candidates.map((c) => {
              const picked = c.product_code === products.recommended_product_code;
              return (
                <li key={c.product_code} className="offers__item" aria-current={picked}>
                  <p className="offers__bank">
                    {c.bank_name}
                    <BankBadge candidate={c} />
                    {picked && <span className="badge badge--pick">추천</span>}
                  </p>
                  <p className="offers__name muted">{productOnly(c.bank_name, c.product_name)}</p>
                  <dl className="offers__figures">
                    <div>
                      <dt>내 금리</dt>
                      <dd className="num">{formatRate(c.expected_rate)}</dd>
                    </div>
                    <div>
                      <dt>만기 수령액</dt>
                      <dd className="num">{formatWon(c.expected_maturity_amount)}</dd>
                    </div>
                  </dl>
                </li>
              );
            })}
          </ul>
        </>
      )}
    </section>
  );
}

/** 월 납입액을 어떻게 정했는지 (숫자는 백엔드 계산값 그대로) */
function DepositBasisNote({ basis, cut }: { basis: DepositBasis; cut: string }) {
  if (basis.limited_by === 'goal') {
    return (
      <p className="savings__basis num">
        목표에 필요한 금액 월 {formatWon(basis.needed)} (만 원 단위 올림)
      </p>
    );
  }
  return (
    <p className="savings__basis num">
      {basis.capacity_label} {formatWon(basis.savings_capacity)}
      {basis.reducible > 0 && (
        <>
          {' '}
          + {cut} 줄이면 {formatWon(basis.reducible)}
        </>
      )}{' '}
      = {formatWon(basis.possible)} → 만 원 단위로 {formatWon(basis.deposit)}
    </p>
  );
}

/** 제주 지역은행은 표시하고, 다른 지방은행은 비대면 가입 가능 여부를 알린다 */
function BankBadge({ candidate }: { candidate: ProductCandidate }) {
  const online = candidate.online_signup;
  if (candidate.bank_kind === 'jeju')
    return <span className="badge badge--jeju">제주 지역은행</span>;
  if (candidate.bank_kind === 'regional') {
    return (
      <span className="badge">{online ? '지방은행 · 비대면 가입' : '지방은행 · 영업점 가입'}</span>
    );
  }
  if (online === false) return <span className="badge">영업점 가입</span>;
  return null;
}
