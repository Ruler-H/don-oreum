import type { ProductComparison } from '../api/types';
import { formatRate, formatWon } from '../lib/format';

type Props = { products: ProductComparison; title?: string };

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
          <p className="savings__name">
            {recommended.bank_name} {recommended.product_name}
          </p>
          <p className="savings__maturity num">
            만기 {formatWon(recommended.expected_maturity_amount)}
          </p>
          <p className="muted num">
            내가 받을 금리 {formatRate(recommended.expected_rate)} (최고{' '}
            {formatRate(recommended.max_rate)})
          </p>
          <ul className="conditions">
            {(recommended.preferential_conditions ?? []).map((c, i) => (
              <li key={`${c.text}-${i}`} data-achievable={String(c.achievable)}>
                <span className="conditions__mark" aria-hidden="true">
                  {c.achievable === true ? '○' : c.achievable === false ? '×' : '?'}
                </span>
                <span>
                  {c.text}
                  {c.rate_bonus != null && <span className="num"> +{c.rate_bonus}%p</span>}
                </span>
                <span className="visually-hidden">
                  {c.achievable === true ? '충족' : c.achievable === false ? '미충족' : '확인 필요'}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}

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
                    <br />
                    <span className="muted">{c.product_name}</span>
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
