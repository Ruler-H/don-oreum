import type { EnrolledSaving } from '../api/types';

type Name = EnrolledSaving['name'];
/** 고를 수 있는 정책 적금·청약 (백엔드 schemas.ENROLLABLE_SAVINGS 와 같다) */
export const ENROLLABLE: Name[] = [
  '청년미래적금',
  '청년도약계좌',
  '청년내일저축계좌',
  '청년주택드림청약통장',
];
const MAN = 10_000;

/** 체크한 상품 하나: 월 납입액(만 원, 모르면 undefined)·가입 월(YYYY-MM)·목표에 포함 */
export type EnrolledEntry = { amount?: number; start?: string; include?: boolean };
/** 체크한 상품 → 입력값. 키가 있으면 가입 중 */
export type EnrolledValue = Partial<Record<Name, EnrolledEntry>>;

export function toEnrolled(value: EnrolledValue): EnrolledSaving[] {
  return ENROLLABLE.filter((name) => name in value).map((name) => {
    const entry = value[name] ?? {};
    return {
      name,
      monthly_amount: Math.max(0, entry.amount ?? 0) * MAN,
      start_month: entry.start ? `${entry.start}-01` : null,
      include_in_goal: Boolean(entry.include && entry.start),
    };
  });
}

export function fromEnrolled(items: EnrolledSaving[] | undefined): EnrolledValue {
  return Object.fromEntries(
    (items ?? []).map((e) => [
      e.name,
      {
        amount: e.monthly_amount ? e.monthly_amount / MAN : undefined,
        start: e.start_month ? e.start_month.slice(0, 7) : undefined,
        include: e.include_in_goal ?? false,
      },
    ]),
  );
}

/** 넣고 있는 정책 적금 월 합계 (만 원, 입력 중 미리 보기용) */
export function enrolledMan(value: EnrolledValue): number {
  return Object.values(value).reduce<number>((sum, e) => sum + (e?.amount ?? 0), 0);
}

/** 목표에 포함한다고 했는데 가입 월이 없는 상품 (제출 전에 채워야 한다) */
export function missingStart(value: EnrolledValue): Name[] {
  return ENROLLABLE.filter((name) => value[name]?.include && !value[name]?.start);
}

/** 가입 월 입력의 최댓값: 이번 달 (YYYY-MM) */
export function thisMonth(today = new Date()): string {
  return `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}`;
}
