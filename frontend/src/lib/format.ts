// 숫자 표기. 백엔드(agents/narration.py)와 같은 형식을 쓴다. 계산은 하지 않는다.

/** 335000 → '33만 5,000원', 2300000 → '230만 원' */
export function formatWon(amount: number): string {
  const sign = amount < 0 ? '-' : '';
  const value = Math.abs(Math.round(amount));
  const man = Math.floor(value / 10_000);
  const rest = value % 10_000;
  if (man && rest)
    return `${sign}${man.toLocaleString('ko-KR')}만 ${rest.toLocaleString('ko-KR')}원`;
  if (man) return `${sign}${man.toLocaleString('ko-KR')}만 원`;
  return `${sign}${rest.toLocaleString('ko-KR')}원`;
}

/** 4.1 → '연 4.1%' */
export function formatRate(rate: number): string {
  return `연 ${Number(rate.toFixed(2))}%`;
}

/** 13.7 → '14회' */
export function formatCount(count: number): string {
  return `${Math.round(count)}회`;
}

/** 0.2234 → '22%' */
export function formatShare(share: number): string {
  return `${Math.round(share * 100)}%`;
}

/** '카카오뱅크' + '카카오뱅크 AI 목표적금' → '카카오뱅크 AI 목표적금' (은행 이름을 두 번 쓰지 않는다) */
export function productLabel(bank: string, product: string): string {
  return product.startsWith(bank) ? product : `${bank} ${product}`;
}

/** 은행 이름 아래 줄에 쓸 상품 이름: 앞의 은행 이름을 뺀다 */
export function productOnly(bank: string, product: string): string {
  return product.startsWith(bank) ? product.slice(bank.length).trim() || product : product;
}

/** 금감원 공시월 '202611' → '금감원 공시 2026년 11월 기준' (모르면 null) */
export function disclosureLabel(month: string | null | undefined): string | null {
  const m = month?.match(/^(\d{4})(\d{2})$/);
  return m ? `금감원 공시 ${m[1]}년 ${Number(m[2])}월 기준` : null;
}

/** '2026-11-05' → '2026.11.5' */
export function formatDay(day: string): string {
  const [y, m, d] = day.split('-').map(Number);
  return `${y}.${m}.${d}`;
}
