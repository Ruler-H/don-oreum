import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { SpendingAnalysis } from '../api/types';
import { SpendingSection } from './SpendingSection';

// 항목별 입력: 목표까지 모자라 줄여 볼 항목을 제안하고, 탐나는전은 최대치 (숫자는 백엔드 값)
const BY_CATEGORY: SpendingAnalysis = {
  user_id: 'guest',
  period_start: '2026-12-03',
  period_end: '2026-12-03',
  monthly_income: 2_500_000,
  monthly_spending: 1_800_000,
  savings_capacity: 700_000,
  category_breakdown: [
    { category: '주거', monthly_amount: 800_000, share: 0.4444 },
    { category: '식비', monthly_amount: 500_000, share: 0.2778 },
  ],
  monthly_card_spending: 0,
  auto_debit_count: 0,
  leaks: [
    {
      leak_type: 'other',
      title: '식비',
      category: '식비',
      monthly_amount: 500_000,
      monthly_count: 0,
      reducible_amount: 60_000,
      reason:
        '입력한 식비 지출 월 50만 원 중 6만 원을 줄이면 목표 기간 안에 모으는 데 보탤 수 있어요.',
      tip: '배달 대신 장보기로 미리 준비하고, 외식은 횟수를 정해 두세요.',
      evidence_tx_ids: [],
    },
  ],
  local_currency: {
    name: '탐나는전',
    estimated: true,
    reduced_by_cuts: 0,
    eligible_monthly_spending: 500_000,
    items: [{ subcategory: '식비', monthly_amount: 500_000 }],
    reward_rate: 0.1,
    monthly_payment_cap: 2_000_000,
    monthly_saving: 50_000,
    policy_note: '12월 월 결제 한도 200만 원',
    source: '제주특별자치도 발표',
    source_links: [],
    included_merchants: [],
    excluded_merchants: [],
  },
  transactions_known: false,
  summary: '매달 250만 원을 벌고 180만 원을 써서 70만 원이 남아요.',
  ai_explained: false,
};

describe('SpendingSection (항목별 입력)', () => {
  it("'새는 돈' 대신 목표를 위해 줄여 볼 지출로, 횟수 대신 입력한 한 달 지출로 보여 준다", () => {
    render(<SpendingSection spending={BY_CATEGORY} />);

    expect(screen.getByRole('heading', { name: '목표를 위해 줄여 볼 지출' })).toBeInTheDocument();
    expect(screen.queryByText(/새는 돈 TOP/)).not.toBeInTheDocument();
    expect(screen.getByText('입력한 한 달 지출')).toBeInTheDocument();
    expect(screen.getByText('줄이면 매달 6만 원')).toBeInTheDocument();
  });

  it("카테고리 그래프의 표시도 '새는 돈'이 아니라 '줄일 곳'", () => {
    render(<SpendingSection spending={BY_CATEGORY} />);

    const bars = screen.getByRole('list', { name: '카테고리별 월평균 지출' });
    expect(bars).toHaveTextContent('식비줄일 곳');
    expect(bars).not.toHaveTextContent('새는 돈');
  });

  it("거래 내역에서 찾은 곳은 그대로 '새는 돈'", () => {
    render(<SpendingSection spending={{ ...BY_CATEGORY, transactions_known: true }} />);

    const bars = screen.getByRole('list', { name: '카테고리별 월평균 지출' });
    expect(bars).toHaveTextContent('식비새는 돈');
  });

  it('탐나는전은 입력한 식비·카페 기준 최대치라고 밝힌다', () => {
    render(<SpendingSection spending={BY_CATEGORY} />);

    expect(screen.getByText('최대 매달 5만 원 돌려받아요')).toBeInTheDocument();
    expect(screen.getByText(/동네 가맹점에서 결제할 때의 최대치예요/)).toBeInTheDocument();
  });
});

describe('SpendingSection 탐나는전', () => {
  it('새는 돈 줄이기와 겹쳐 뺀 금액을 밝힌다', () => {
    const local = { ...BY_CATEGORY.local_currency!, estimated: false, reduced_by_cuts: 18_000 };
    render(
      <SpendingSection
        spending={{ ...BY_CATEGORY, transactions_known: true, local_currency: local }}
      />,
    );

    expect(
      screen.getByText(/위에서 줄이자고 한 지출과 겹치는 월 1만 8,000원은 빼고 계산했어요/),
    ).toBeInTheDocument();
  });

  it('겹친 금액이 없으면 안내하지 않는다', () => {
    render(<SpendingSection spending={BY_CATEGORY} />);

    expect(screen.queryByText(/겹치는 월/)).not.toBeInTheDocument();
  });
});
