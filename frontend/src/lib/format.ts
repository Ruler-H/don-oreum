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
