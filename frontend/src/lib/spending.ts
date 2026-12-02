import type {
  CategoryInput,
  SetAsideTx,
  Statement,
  StatementPreview,
  StatementTx,
} from '../api/types';

export type SpendingMode = 'none' | 'statement' | 'categories';
type Category = CategoryInput['category'];

/** 항목별 입력 칸 (만 원). 백엔드 CategoryInput 분류 중 자주 쓰는 것만 */
export const CATEGORY_FIELDS: { category: Category; label: string }[] = [
  { category: '주거', label: '주거 (월세·관리비·공과금)' },
  { category: '식비', label: '식비 (외식·배달·장보기)' },
  { category: '카페', label: '카페' },
  { category: '교통', label: '교통 (대중교통·유류비·항공권)' },
  { category: '통신', label: '통신' },
  { category: '구독', label: '구독 (OTT·음악·멤버십)' },
  { category: '쇼핑', label: '쇼핑' },
  { category: '여가', label: '여가·모임' },
  { category: '기타', label: '그 밖의 지출 (보험·의료 등)' },
];

export type SpendingValue = {
  mode: SpendingMode;
  statement: Statement | null;
  /** 빼 둔 출금(set_aside) 중 사용자가 지출에 넣기로 한 것의 tx_id */
  included: string[];
  /** 넣기로 한 것을 더해 서버가 다시 낸 월평균 (없으면 statement 의 값) */
  preview: StatementPreview | null;
  /** 항목별 한 달 지출 (만 원) */
  amounts: Partial<Record<Category, number>>;
};

export const NO_SPENDING: SpendingValue = {
  mode: 'none',
  statement: null,
  included: [],
  preview: null,
  amounts: {},
};

/** 빼 둔 이유 (백엔드 SetAsideTx.reason) */
export const SET_ASIDE_REASONS: Record<SetAsideTx['reason'], string> = {
  loan: '대출 상환',
  deposit: '보증금·목돈',
  account: '계좌로 보낸 이체',
  large: '한 번에 나간 큰 출금',
};

/** 분석에 보낼 지출: 남긴 거래 + 빼 둔 것 중 넣기로 한 것 */
export function chosenTransactions(value: SpendingValue): StatementTx[] {
  if (!value.statement) return [];
  const included = new Set(value.included);
  return [
    ...value.statement.transactions,
    ...(value.statement.set_aside ?? []).filter((a) => included.has(a.tx.tx_id)).map((a) => a.tx),
  ];
}

/** '2026-11-09T10:00:00' → '11.9' */
export function shortDate(at: string): string {
  const [, m, d] = at.slice(0, 10).split('-').map(Number);
  return `${m}.${d}`;
}

const MAN = 10_000;

/** 항목별 입력(만 원) → 백엔드 계약 (0·빈 칸은 뺀다) */
export function categoryInputs(amounts: SpendingValue['amounts']): CategoryInput[] {
  return CATEGORY_FIELDS.flatMap(({ category }) => {
    const man = amounts[category];
    return man && man > 0 ? [{ category, monthly_amount: man * MAN }] : [];
  });
}

/** '2026.9.1~11.29 (3개월 평균)' */
export function periodLabel(statement: Pick<Statement, 'period_start' | 'period_end' | 'months'>) {
  const [y1, m1, d1] = statement.period_start.split('-').map(Number);
  const [y2, m2, d2] = statement.period_end.split('-').map(Number);
  const end = y1 === y2 ? `${m2}.${d2}` : `${y2}.${m2}.${d2}`;
  return `${y1}.${m1}.${d1}~${end} (${statement.months}개월 평균)`;
}
