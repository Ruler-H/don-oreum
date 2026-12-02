import type { DepositBasis, ProductCandidate, ProductComparison } from '../api/types';
import { formatRate, formatWon, productLabel, productOnly } from '../lib/format';
import { PolicySavingsCompare } from './PolicySavingsCompare';

type Props = { products: ProductComparison; title?: string };

type Condition = NonNullable<ProductCandidate['preferential_conditions']>[number];

/** 우대 조건 상태: 지금 그대로 충족 / 계좌·카드를 옮기면 충족 / 미충족 / 확인 필요 */
function conditionStatus(c: Condition): { mark: string; label: string; state: string } {
  if (c.achievable === true && c.requires_switch) {
    return { mark: '△', label: '옮기면 충족', state: 'switch' };
  }
  if (c.achievable === true) return { mark: '○', label: '충족', state: 'true' };
  if (c.achievable === false) return { mark: '×', label: '미충족', state: 'false' };
  return { mark: '?', label: '확인 필요', state: 'null' };
}

export function SavingsSection({ products, title = '3. 적금 시작' }: Props) {
  const recommended = products.candidates.find(
    (c) => c.product_code === products.recommended_product_code,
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
          {products.deposit_basis && <DepositBasisNote basis={products.deposit_basis} />}
          <p className="savings__name">
            {productLabel(recommended.bank_name, recommended.product_name)}
          </p>
          <p className="savings__maturity num">
            만기 {formatWon(recommended.expected_maturity_amount)}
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
          <h3 className="subsection-title">비교한 적금</h3>
          <table className="table">
            <thead>
              <tr>
                <th scope="col">상품</th>
                <th scope="col">내 금리</th>
                <th scope="col">만기 수령액</th>
              </tr>
            </thead>
            <tbody>
              {products.candidates.map((c) => (
                <tr
                  key={c.product_code}
                  aria-current={c.product_code === products.recommended_product_code}
                >
                  <th scope="row">
                    {c.bank_name}
                    <BankBadge candidate={c} />
                    <br />
                    <span className="muted">{productOnly(c.bank_name, c.product_name)}</span>
                  </th>
                  <td className="num">{formatRate(c.expected_rate)}</td>
                  <td className="num">{formatWon(c.expected_maturity_amount)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </section>
  );
}

/** 월 납입액을 어떻게 정했는지 (숫자는 백엔드 계산값 그대로) */
function DepositBasisNote({ basis }: { basis: DepositBasis }) {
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
      {basis.reducible > 0 && <> + 새는 돈 줄이면 {formatWon(basis.reducible)}</>} ={' '}
      {formatWon(basis.possible)} → 만 원 단위로 {formatWon(basis.deposit)}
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
