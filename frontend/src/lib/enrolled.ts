import type { EnrolledSaving } from '../api/types';

type Name = EnrolledSaving['name'];
/** 고를 수 있는 정책 적금 (백엔드 schemas.ENROLLABLE_SAVINGS 와 같다) */
export const ENROLLABLE: Name[] = ['청년미래적금', '청년도약계좌', '청년내일저축계좌'];
const MAN = 10_000;

/** 체크한 상품 → 월 납입액(만 원, 모르면 undefined). 키가 있으면 가입 중 */
export type EnrolledValue = Partial<Record<Name, number | undefined>>;

export function toEnrolled(value: EnrolledValue): EnrolledSaving[] {
  return ENROLLABLE.filter((name) => name in value).map((name) => ({
    name,
    monthly_amount: Math.max(0, value[name] ?? 0) * MAN,
  }));
}

export function fromEnrolled(items: EnrolledSaving[] | undefined): EnrolledValue {
  return Object.fromEntries(
    (items ?? []).map((e) => [e.name, e.monthly_amount ? e.monthly_amount / MAN : undefined]),
  );
}
