import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest';
import { App } from './App';
import { ApiError } from './api/client';
import * as planApi from './api/plan';
import type { PartialResult, ProgressEvent, QuickPlan, ToolEvent, UserPlan } from './api/types';
import { REQUIRED_LINES } from './lib/disclaimers';
import { formatWon } from './lib/format';
import { forgetSnapshots } from './lib/snapshots';
import fixture from './test/fixtures/plan-u002.json';

const PLAN = fixture as unknown as UserPlan;
// 대출보증 시나리오가 없는 계획 (원래 목표 3,000만 원·24개월 기준 화면을 볼 때)
const PLAN_NO_LOAN = { ...PLAN.plan, goal: PLAN.goal, loan_option: null };
const QUICK: QuickPlan = {
  profile: PLAN.profile,
  goal: PLAN.goal,
  goal_amount: PLAN.goal.target_amount,
  enrolled_in_goal: [],
  monthly_deposit: 500_000,
  assumptions: [
    '월 납입액은 목표 금액을 기간으로 나눈 50만 원으로 계산했어요 (월 소득의 절반까지만).',
  ],
  benefits: PLAN.benefits,
  products: PLAN.products,
  steps: [],
  tool_calls: ['search_policies', 'search_savings'],
  total_seconds: 12,
  degraded: [],
  source: 'live',
  spending_source: 'none',
  revisions: 0,
};
// 지출 정보를 넣은 직접 입력 결과 (사람 결과와 같은 지출 분석·계획·가드레일)
const QUICK_FULL: QuickPlan = {
  ...QUICK,
  assumptions: ['입력한 항목별 한 달 지출로 저축 여력을 계산했어요.'],
  spending_source: 'categories',
  spending: { ...PLAN.spending, leaks: [], transactions_known: false },
  plan: PLAN_NO_LOAN,
  guardrail: PLAN.guardrail,
};
// 지출 정보 없이 낸 결과 (저축 여력은 소득의 절반으로 가정)
const QUICK_NONE: QuickPlan = {
  ...QUICK_FULL,
  assumptions: ['지출 정보가 없어 월 소득의 절반을 저축 여력으로 가정했어요.'],
  spending_source: 'none',
  spending: {
    ...PLAN.spending,
    leaks: [],
    transactions_known: false,
    capacity_assumption: '월 소득의 절반 (가정)',
  },
};

describe('App', () => {
  beforeEach(() => {
    window.history.replaceState(null, '', '/');
    forgetSnapshots();
    vi.spyOn(planApi, 'fetchSnapshot').mockRejectedValue(new ApiError(404, '없음'));
  });
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('헤더 로고는 장식이고 제목은 그대로 돈오름으로 읽힌다', () => {
    render(<App />);

    const title = screen.getByRole('heading', { level: 1, name: '돈오름' });
    const logo = title.querySelector('svg')!;
    expect(logo).toHaveAttribute('aria-hidden', 'true');
  });

  it('페르소나를 고르면 로딩 후 네 단계 결과를 보여 준다', async () => {
    let respond: (plan: UserPlan) => void = () => {};
    const streamPlan = vi
      .spyOn(planApi, 'streamPlan')
      .mockImplementation(() => new Promise((resolve) => (respond = resolve)));
    render(<App />);

    await userEvent.click(screen.getByRole('button', { name: /은별/ }));

    expect(screen.getByRole('status')).toHaveTextContent('보통 15~20초');
    expect(streamPlan).toHaveBeenCalledWith(
      'u002',
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
    respond(PLAN);
    // 진행 중에도 같은 제목의 결과 자리 카드가 있으니, 자리 카드가 모두 결과로 바뀔 때까지 기다린다
    await waitFor(() => expect(document.querySelector('.pending')).toBeNull());
    for (const name of ['1. 지출 점검', '2. 혜택 찾기', '3. 적금 시작', '4. 이번 달 계획']) {
      expect(screen.getByRole('heading', { name })).toBeInTheDocument();
    }
    expect(window.location.search).toBe('?user=u002');
  });

  it('숫자는 백엔드 값을 같은 표기로 보여 준다', async () => {
    vi.spyOn(planApi, 'streamPlan').mockResolvedValue(PLAN);
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: /은별/ }));

    const plan = await screen.findByRole('region', { name: '4. 이번 달 계획' });
    expect(within(plan).getByText(formatWon(PLAN.plan.monthly_saving_target))).toBeInTheDocument(); // 매달 모을 돈
    expect(within(plan).getByText(PLAN.plan.summary)).toBeInTheDocument(); // 문장은 그대로
  });

  it('혜택은 자격별로 나눠 보여 준다', async () => {
    vi.spyOn(planApi, 'streamPlan').mockResolvedValue(PLAN);
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: /은별/ }));

    const benefits = await screen.findByRole('region', { name: '2. 혜택 찾기' });
    expect(within(benefits).getByRole('heading', { name: /확인이 필요해요/ })).toBeInTheDocument();
    expect(within(benefits).getByText('청년 전월세 대출보증')).toBeInTheDocument();
  });

  it('가구 소득 비율의 근거와 가정을 혜택 위에 한 줄로 보여 준다', async () => {
    const basis =
      '가구 소득 판정 기준: 본가 거주 4인 가구, 부모 소득을 합친 가구 월 소득 650만 원(가정) ÷ 2026년 4인 기준 중위소득 649만 4,738원 = 약 100%. 가정한 가구 소득이라 실제 판정과 다를 수 있어요.';
    vi.spyOn(planApi, 'streamPlan').mockResolvedValue({
      ...PLAN,
      benefits: { ...PLAN.benefits, income_basis: basis },
    });
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: /은별/ }));

    const benefits = await screen.findByRole('region', { name: '2. 혜택 찾기' });
    expect(within(benefits).getByText(basis)).toHaveClass('info-box');
  });

  it('새는 돈은 화면용 이름으로, 구독·항공권은 TOP 3 밖이어도 따로 보여 준다', async () => {
    const [base] = PLAN.spending.leaks;
    const leak = (title: string, type: typeof base.leak_type, reducible: number): typeof base => ({
      ...base,
      leak_type: type,
      title,
      subcategory: null,
      monthly_amount: reducible * 2,
      reducible_amount: reducible,
    });
    vi.spyOn(planApi, 'streamPlan').mockResolvedValue({
      ...PLAN,
      spending: {
        ...PLAN.spending,
        leaks: [
          leak('심야 배달', 'delivery', 167_000),
          leak('심야 온라인 쇼핑', 'late_night', 83_000),
          leak('잦은 편의점 소액 결제', 'small_frequent', 21_000),
          leak('구독 4개', 'subscription', 14_900),
          leak('육지 왕복 항공권', 'transport', 14_000),
          leak('잦은 카페 소액 결제', 'small_frequent', 13_000),
        ],
      },
    });
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: /하늘/ }));

    const patterns = await screen.findByRole('list', { name: '눈여겨볼 지출' });
    expect(
      within(patterns)
        .getAllByRole('listitem')
        .map((li) => li.textContent),
    ).toEqual([expect.stringContaining('구독 4개'), expect.stringContaining('육지 왕복 항공권')]);
    // 구독은 횟수(월 4회) 대신 결제 방식
    const subscription = within(patterns).getAllByRole('listitem')[0];
    expect(subscription).toHaveTextContent('매달 자동 결제');
    expect(subscription).not.toHaveTextContent(/월 \d+회/);
    expect(screen.getByText('심야 온라인 쇼핑')).toBeInTheDocument();
    expect(screen.queryByText('잦은 카페 소액 결제')).not.toBeInTheDocument();
  });

  it('지출 점검: 수입을 지출·여력으로 나눈 막대, 새는 돈 아이콘·절감 배지, 새는 카테고리 색, 탐나는전 근거 접기', async () => {
    vi.spyOn(planApi, 'streamPlan').mockResolvedValue(PLAN);
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: /은별/ }));

    const spending = await screen.findByRole('region', { name: '1. 지출 점검' });
    expect(spending.querySelector('.split__spent')).not.toBeNull();
    const leaks = spending.querySelectorAll('.leaks__item');
    expect(leaks.length).toBeGreaterThan(0);
    for (const leak of leaks) {
      expect(leak.querySelector('.leak-icon')).not.toBeNull();
      expect(leak.querySelector('.leaks__saving')).toHaveTextContent(/^줄이면 매달 /);
    }
    // 카페 소액 결제가 새는 돈이라 '카페' 카테고리 막대만 표시
    const bars = within(spending).getByRole('list', { name: '카테고리별 월평균 지출' });
    const cafe = within(bars).getByText('카페').closest('li')!;
    expect(cafe).toHaveAttribute('data-leak', 'true');
    expect(cafe).toHaveTextContent('새는 돈');
    expect(within(bars).getByText('주거').closest('li')).toHaveAttribute('data-leak', 'false');
    // 탐나는전 근거 기사는 접혀 있다
    const more = within(spending).getByText('근거 기사 보기').closest('details')!;
    expect(more).not.toHaveAttribute('open');
  });

  it('적금은 은행 이름을 두 번 쓰지 않고, 계좌를 옮겨야 하는 우대 조건과 월 한도를 보여 준다', async () => {
    const pick = PLAN.products.candidates.find(
      (c) => c.product_code === PLAN.products.recommended_product_code,
    )!;
    const candidate = {
      ...pick,
      bank_name: '카카오뱅크',
      product_name: '카카오뱅크 AI 목표적금',
      max_monthly_limit: 1_000_000,
      preferential_conditions: [
        {
          condition_type: 'salary_transfer' as const,
          text: '급여이체',
          rate_bonus: 0.6,
          achievable: true,
          requires_switch: true,
          note: '월 급여 215만 원 이체 계좌를 이 은행으로 옮기면 충족',
        },
        {
          condition_type: 'marketing_consent' as const,
          text: '마케팅 동의',
          rate_bonus: 0.1,
          achievable: true,
          requires_switch: false,
          note: '가입할 때 마케팅 동의만 하면 충족',
        },
      ],
    };
    vi.spyOn(planApi, 'streamPlan').mockResolvedValue({
      ...PLAN,
      products: { ...PLAN.products, candidates: [candidate] },
    });
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: /은별/ }));

    const savings = await screen.findByRole('region', { name: '3. 적금 시작' });
    // 비교 표 제목에도 상품명이 나온다 (청년미래적금 비교)
    expect(within(savings).getAllByText('카카오뱅크 AI 목표적금').length).toBeGreaterThan(0);
    expect(within(savings).queryByText(/카카오뱅크 카카오뱅크/)).not.toBeInTheDocument();
    expect(within(savings).getByText(/월 한도 100만 원/)).toBeInTheDocument();
    const salary = within(savings).getByText('급여이체').closest('li')!;
    expect(salary).toHaveTextContent('옮기면 충족');
    expect(salary).toHaveTextContent('이체 계좌를 이 은행으로 옮기면 충족');
    expect(within(savings).getByText('마케팅 동의').closest('li')).toHaveTextContent(/충족$/);
    expect(
      within(savings).getByText(/급여 계좌·카드를 이 은행으로 옮기는 조건/),
    ).toBeInTheDocument();
  });

  it('정부 기여금 적금은 같은 조건으로 추천 적금과 비교해 더 받는 금액과 신청 기간 안내를 보여 준다', async () => {
    const [first] = PLAN.benefits.benefits;
    const note =
      '지금은 신청 기간이 아니에요. 2차 모집(2026년 10월 7~16일)이 끝났고, 3차 모집은 2027년 정부 예산이 확정된 뒤 공고될 예정이에요.';
    vi.spyOn(planApi, 'streamPlan').mockResolvedValue({
      ...PLAN,
      benefits: {
        ...PLAN.benefits,
        benefits: [
          {
            ...first,
            benefit_id: 'future',
            name: '청년미래적금',
            eligibility: 'eligible',
            benefit_type: 'asset_matching',
            application_note: note,
          },
        ],
      },
      products: {
        ...PLAN.products,
        policy_option: {
          benefit_id: 'future',
          name: '청년미래적금',
          monthly_deposit: 300_000,
          monthly_limit: 500_000,
          term_months: 36,
          base_rate: 5,
          contribution_rate: 6,
          preferred_applied: false,
          preferred_contribution_rate: 12,
          interest: 832_500,
          government_contribution: 648_000,
          maturity_amount: 12_280_500,
          compare_product_code: 'KAKAO',
          compare_bank_name: '카카오뱅크',
          compare_product_name: '카카오뱅크 AI 목표적금',
          compare_rate: 5,
          compare_after_tax_interest: 704_300,
          compare_maturity_amount: 11_504_300,
          extra_amount: 776_200,
          open_now: false,
          application_note: note,
          notes: ['36개월을 채워야 기여금과 비과세를 받아요. 일반 중도해지하면 둘 다 받지 못해요.'],
          source_url: 'https://www.korea.kr/news/policyNewsView.do?newsId=148972819',
          preferred_extra_contribution: 648_000,
          preferred_note:
            '회사가 중소기업이고 개인 소득 3,600만 원·가구 중위소득 150% 이하이면 우대형이에요.',
        },
      },
    });
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: /은별/ }));

    const savings = await screen.findByRole('region', { name: '3. 적금 시작' });
    expect(
      within(savings).getByText((_, el) => el?.className === 'policy__extra'),
    ).toHaveTextContent('정부가 보태 주니 청년미래적금이 77만 6,200원 더 많아요');
    const row = within(savings).getByRole('row', { name: /36개월 뒤 받는 돈/ });
    expect(row).toHaveTextContent('1,228만 500원');
    expect(row).toHaveTextContent('1,150만 4,300원');
    expect(within(savings).getByRole('row', { name: /정부 기여금/ })).toHaveTextContent(
      '64만 8,000원',
    );
    expect(within(savings).getByText(note)).toBeInTheDocument();
    expect(within(savings).getByText(/일반 중도해지하면/)).toBeInTheDocument();
    // 36개월 뒤 받는 돈 막대 두 개와 그 사이의 차이 금액
    const bars = within(savings).getByRole('group', { name: '36개월 뒤 받는 돈 비교' });
    expect(bars.querySelectorAll('.maturity__bar')).toHaveLength(2);
    expect(bars.querySelector('.maturity__diff')).toHaveTextContent('+77만 6,200원');
    expect(
      within(savings).getByText(/회사가 중소기업이면 우대형\(기여금 12%\)이라 기여금이/),
    ).toHaveTextContent('64만 8,000원 더 붙어요');

    const benefits = screen.getByRole('region', { name: '2. 혜택 찾기' });
    expect(within(benefits).getByText(note)).toBeInTheDocument();
    // 자격은 맞아도 모집이 끝났으면 '받을 수 있어요'가 아니라 '다음 모집 대기'
    const waiting = within(benefits)
      .getByRole('heading', { name: /자격 맞음 · 다음 모집 대기/ })
      .closest('div')!;
    expect(waiting).toHaveTextContent('청년미래적금');
    expect(within(benefits).queryByRole('heading', { name: /받을 수 있어요/ })).toBeNull();
  });

  it('비교한 적금은 카드 목록이고 추천 상품을 강조, 우대 조건은 체크리스트', async () => {
    vi.spyOn(planApi, 'streamPlan').mockResolvedValue(PLAN);
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: /은별/ }));

    const savings = await screen.findByRole('region', { name: '3. 적금 시작' });
    const offers = within(savings).getByRole('list', { name: '비교한 적금' });
    const picked = [...offers.querySelectorAll('.offers__item')].filter(
      (li) => li.getAttribute('aria-current') === 'true',
    );
    expect(picked).toHaveLength(1);
    expect(picked[0]).toHaveTextContent('추천');
    expect(within(savings).queryByRole('table', { name: /비교한 적금/ })).not.toBeInTheDocument();
    // 만기 금액은 라벨과 따로, 우대 조건 충족은 ✓
    expect(savings.querySelector('.savings__maturity-label')).toHaveTextContent(
      /개월 뒤 만기에 받는 돈/,
    );
    const met = savings.querySelector(".conditions li[data-achievable='true'] .conditions__mark");
    expect(met).toHaveTextContent('✓');
  });

  it('대출·보증은 받을 수 있어요와 나눠 심사가 있다고 알린다', async () => {
    const [first] = PLAN.benefits.benefits;
    const item = (
      id: string,
      eligibility: typeof first.eligibility,
      type: typeof first.benefit_type,
    ) => ({
      ...first,
      benefit_id: id,
      name: id,
      eligibility,
      benefit_type: type,
      application_note: null,
    });
    vi.spyOn(planApi, 'streamPlan').mockResolvedValue({
      ...PLAN,
      benefits: {
        ...PLAN.benefits,
        benefits: [
          item('청년미래적금', 'eligible', 'asset_matching'),
          item('청년 전월세 대출보증', 'eligible', 'loan'),
          item('청년전용 보증부 월세대출', 'needs_check', 'loan'),
        ],
      },
    });
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: /은별/ }));

    const benefits = await screen.findByRole('region', { name: '2. 혜택 찾기' });
    const group = (title: RegExp) =>
      within(benefits).getByRole('heading', { name: title }).closest('div')!;
    expect(group(/받을 수 있어요/)).toHaveTextContent('청년미래적금');
    expect(group(/받을 수 있어요/)).not.toHaveTextContent('대출보증');
    expect(group(/신청할 수 있는 대출·보증/)).toHaveTextContent('청년 전월세 대출보증');
    expect(group(/신청할 수 있는 대출·보증/)).toHaveTextContent('금융기관 심사');
    expect(group(/확인이 필요해요/)).toHaveTextContent('청년전용 보증부 월세대출대출·보증');
  });

  it('처리 시간 요약은 띄어 쓰고, 단계 설명은 모바일 한 칸에 들어가게 짧게 쓴다', async () => {
    const sequential = PLAN.steps.reduce((sum, st) => sum + st.seconds, 0);
    vi.spyOn(planApi, 'streamPlan').mockResolvedValue({
      ...PLAN,
      source: 'live',
      total_seconds: sequential - 1, // 동시 실행 효과가 작은 경우
    });
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: /은별/ }));

    // 에이전트·도구 호출 수를 먼저 보여 주고, 동시 실행 효과가 작으면(1초) 비교하지 않는다
    const summary = await screen.findByText(/만에 계획을 만들었어요/);
    expect(summary).toHaveTextContent(
      new RegExp(`에이전트 \\d개가 MCP 도구 ${PLAN.tool_calls.length}개를 불러 [\\d.]+초 만에`),
    );
    expect(summary).not.toHaveTextContent('하나씩 차례로');
    const steps = screen.getByRole('navigation', { name: '오름 단계' });
    const details = Array.from(steps.querySelectorAll('.steps__detail')).map((d) => d.textContent);
    expect(details).toEqual([
      expect.stringMatching(/^새는 돈 \d곳$/),
      expect.stringMatching(/^혜택 \d+개$/),
      expect.stringMatching(/^연 [\d.]+%$/),
      expect.stringMatching(/^할 일 \d+개$/),
    ]);
  });

  it('해당하지 않는 혜택에는 금액을 보이지 않는다', async () => {
    const [first] = PLAN.benefits.benefits;
    const benefit = (id: string, eligibility: typeof first.eligibility) => ({
      ...first,
      benefit_id: id,
      name: `${id} 사업`,
      eligibility,
      estimated_monthly_value: 200_000,
    });
    vi.spyOn(planApi, 'streamPlan').mockResolvedValue({
      ...PLAN,
      benefits: {
        ...PLAN.benefits,
        benefits: [benefit('확인', 'needs_check'), benefit('없음', 'ineligible')],
      },
    });
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: /은별/ }));

    const benefits = await screen.findByRole('region', { name: '2. 혜택 찾기' });
    const row = (name: string) => within(benefits).getByText(name).closest('li')!;
    expect(row('확인 사업')).toHaveTextContent('자격 충족 시 월 20만 원');
    expect(row('확인 사업').querySelector('.benefits__amount')).toHaveTextContent('20만 원');
    expect(row('없음 사업')).not.toHaveTextContent('20만 원');
    // 해당하지 않아요는 접힌 채 개수만, 펼치면 목록
    const closed = within(benefits)
      .getByRole('heading', { name: /해당하지 않아요/ })
      .closest('details')!;
    expect(closed).not.toHaveAttribute('open');
    expect(closed.querySelector('summary')).toHaveTextContent('해당하지 않아요 1');
    // 상태마다 다른 표시
    const mark = (title: RegExp) =>
      within(benefits).getByRole('heading', { name: title }).querySelector('.benefits__mark');
    expect(mark(/확인이 필요해요/)).toHaveTextContent('?');
    expect(mark(/해당하지 않아요/)).toHaveTextContent('×');
  });

  it('오류가 나면 메시지와 다시 시도 버튼을 보여 준다', async () => {
    const streamPlan = vi
      .spyOn(planApi, 'streamPlan')
      .mockRejectedValueOnce(new ApiError(502, 'bad gateway'))
      .mockResolvedValueOnce(PLAN);
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: /하늘/ }));

    expect(await screen.findByRole('alert')).toHaveTextContent('계획을 만드는 중 문제가 생겼어요');
    await userEvent.click(screen.getByRole('button', { name: '다시 시도' }));

    expect(await screen.findByRole('heading', { name: '1. 지출 점검' })).toBeInTheDocument();
    expect(streamPlan).toHaveBeenCalledTimes(2);
  });

  it('?user= 로 열면 그 페르소나를 바로 불러온다', async () => {
    window.history.replaceState(null, '', '/?user=u003');
    const streamPlan = vi.spyOn(planApi, 'streamPlan').mockResolvedValue(PLAN);
    render(<App />);

    expect(screen.getByRole('button', { name: /바다/ })).toHaveAttribute('aria-pressed', 'true');
    await screen.findByRole('heading', { name: '1. 지출 점검' });
    expect(streamPlan).toHaveBeenCalledWith(
      'u003',
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
  });

  it('가드레일이 block 하면 계획 대신 안전 안내를 보여 준다', async () => {
    const blocked = {
      ...PLAN,
      guardrail: {
        verdict: 'block' as const,
        issues: [
          {
            rule_id: 'TEXT_ADVICE_LLM',
            severity: 'error' as const,
            path: 'plan.summary',
            message: 'x',
          },
        ],
        disclaimers: PLAN.guardrail.disclaimers,
      },
    };
    vi.spyOn(planApi, 'streamPlan').mockResolvedValue(blocked);
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: /은별/ }));

    expect(await screen.findByRole('alert')).toHaveTextContent('이번 계획은 보여 드리지 않아요');
    expect(screen.queryByRole('heading', { name: '4. 이번 달 계획' })).not.toBeInTheDocument();
  });

  it('고지 문구는 가드레일 결과를 쓴다', async () => {
    vi.spyOn(planApi, 'streamPlan').mockResolvedValue(PLAN);
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: /은별/ }));
    await screen.findByRole('heading', { name: '1. 지출 점검' });

    for (const line of PLAN.guardrail.disclaimers ?? []) {
      expect(screen.getByText(line)).toBeInTheDocument();
    }
  });

  it('에이전트가 시작·끝날 때마다 진행 상황과 오름 단계를 바꾼다', async () => {
    let onStep: (e: ProgressEvent) => void = () => {};
    let respond: (plan: UserPlan) => void = () => {};
    vi.spyOn(planApi, 'streamPlan').mockImplementation((_id, options) => {
      onStep = options?.onStep ?? onStep;
      return new Promise((resolve) => (respond = resolve));
    });
    const step = (
      status: ProgressEvent['status'],
      agent: ProgressEvent['agent'],
      seconds: number | null = null,
    ) => act(() => onStep({ status, agent, step: agent, at: 0, seconds }));
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: /은별/ }));
    const agents = screen.getByRole('list', { name: '에이전트 진행 상황' });
    const row = (name: string) => within(agents).getByText(name).closest('li')!;

    step('start', 'data');
    step('done', 'data', 1.2);
    step('start', 'spending');
    step('start', 'benefits');
    step('start', 'products');

    // 세 에이전트가 동시에 일한다: 한 줄에 나란히, 작업 중 아이콘
    const together = within(agents).getByText('동시에 일하는 에이전트 3개').closest('li')!;
    for (const name of ['지출 분석', '혜택 탐색', '상품 비교']) {
      expect(row(name)).toHaveTextContent('일하는 중');
      expect(row(name)).toHaveAttribute('data-status', 'running');
      expect(together).toContainElement(row(name));
    }
    expect(row('데이터 조회')).toHaveTextContent('1.2초');
    expect(row('데이터 조회').querySelector('.agents__icon')).toHaveTextContent('✓');
    expect(row('플래너')).toHaveTextContent('기다리는 중');
    // 깃발: 아직 끝난 단계가 없다
    expect(
      screen.getByRole('img', { name: '오름 4단계 중 0단계까지 올랐어요' }),
    ).toBeInTheDocument();

    step('done', 'spending', 2.9);
    // 지출 점검(데이터 조회 + 지출 분석)이 끝나면 깃발이 한 칸 오른다
    expect(
      screen.getByRole('img', { name: '오름 4단계 중 1단계까지 올랐어요' }),
    ).toBeInTheDocument();
    const steps = screen.getByRole('navigation', { name: '오름 단계' });
    expect(
      within(steps).getByText('지출 점검', { selector: 'li *' }).closest('li'),
    ).toHaveAttribute('data-status', 'done');
    expect(
      within(steps).getByText('혜택 찾기', { selector: 'li *' }).closest('li'),
    ).toHaveAttribute('data-status', 'running');
    expect(
      within(steps).getByText('이번 달 계획', { selector: 'li *' }).closest('li'),
    ).toHaveAttribute('data-status', 'waiting');

    respond(PLAN);
    expect(await screen.findByText(/만에 계획을 만들었어요/)).toBeInTheDocument();
    expect(screen.queryByRole('list', { name: '에이전트 진행 상황' })).not.toBeInTheDocument();
  });

  it('동시 실행으로 줄인 시간이 크면 하나씩 했을 때와 비교한다', async () => {
    const steps = PLAN.steps.map((st) => ({ ...st, seconds: 6 }));
    vi.spyOn(planApi, 'streamPlan').mockResolvedValue({
      ...PLAN,
      source: 'live',
      steps,
      total_seconds: 20,
    });
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: /은별/ }));

    const summary = await screen.findByText(/만에 계획을 만들었어요/);
    expect(summary).toHaveTextContent(
      `하나씩 차례로 했다면 걸렸을 약 ${(steps.length * 6).toFixed(1)}초보다 빨랐어요`,
    );
  });

  it('첫 화면: 오름 일러스트에 네 단계, 페르소나 이야기 배지, 직접 입력 버튼', async () => {
    vi.spyOn(planApi, 'streamPlan').mockImplementation(() => new Promise(() => {}));
    render(<App />);

    const hero = screen.getByRole('img', { name: /오름을 오르는 네 단계/ });
    expect(hero).toHaveAccessibleName(
      '오름을 오르는 네 단계: 지출 점검, 혜택 찾기, 적금 시작, 이번 달 계획',
    );
    expect(hero.querySelectorAll('.hero__stop')).toHaveLength(4);
    for (const [name, keyword] of [
      ['하늘', '새는 돈'],
      ['은별', '전세 보증금'],
      ['바다', '첫 적금'],
    ]) {
      expect(screen.getByRole('button', { name: new RegExp(name) })).toHaveTextContent(keyword);
    }
    const quick = screen.getByRole('button', { name: '내 조건으로 해 보기' });
    expect(quick).toHaveClass('button');

    expect(document.title).toBe('돈오름 · 제주 청년 머니 코치');

    // 사람을 고르면 일러스트는 접고 결과의 오름 단계를 보여 준다. 탭 제목도 그 사람으로
    await userEvent.click(screen.getByRole('button', { name: /은별/ }));
    expect(document.title).toBe('은별님의 이번 달 계획 · 돈오름');
    expect(screen.queryByRole('img', { name: /오름을 오르는 네 단계/ })).not.toBeInTheDocument();
  });

  it('서버에 닿지 못하면 미리 받아 둔 스냅샷을 안내와 함께 보여 준다', async () => {
    vi.spyOn(planApi, 'fetchSnapshot').mockResolvedValue({ ...PLAN, source: 'snapshot' });
    vi.spyOn(planApi, 'streamPlan').mockRejectedValue(new TypeError('Failed to fetch'));
    render(<App />);
    await vi.waitFor(() => expect(localStorage.getItem('don-oreum:snapshot:u002')).not.toBeNull());

    await userEvent.click(screen.getByRole('button', { name: /은별/ }));

    expect(await screen.findByText(/미리 확인해 둔 결과/)).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: '4. 이번 달 계획' })).toBeInTheDocument();
    expect(screen.queryByText(/만에 계획을 만들었어요/)).not.toBeInTheDocument();
  });

  it('스냅샷이 없으면 오류를 그대로 보여 준다', async () => {
    vi.spyOn(planApi, 'fetchSnapshot').mockRejectedValue(new ApiError(404, '없음'));
    vi.spyOn(planApi, 'streamPlan').mockRejectedValue(new TypeError('Failed to fetch'));
    render(<App />);

    await userEvent.click(screen.getByRole('button', { name: /은별/ }));

    expect(await screen.findByRole('alert')).toHaveTextContent('서버에 연결하지 못했어요');
  });

  it('일부 에이전트가 대체 결과를 쓰면 알린다', async () => {
    vi.spyOn(planApi, 'streamPlan').mockResolvedValue({ ...PLAN, degraded: ['benefits'] });
    render(<App />);

    await userEvent.click(screen.getByRole('button', { name: /은별/ }));

    expect(await screen.findByText(/혜택 탐색은 시간이 오래 걸려/)).toBeInTheDocument();
  });

  it('에이전트가 부르는 MCP 도구를 그 아래에 보여 준다', async () => {
    let onTool: (e: ToolEvent) => void = () => {};
    vi.spyOn(planApi, 'streamPlan').mockImplementation((_id, options) => {
      onTool = options?.onTool ?? onTool;
      return new Promise(() => {});
    });
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: /은별/ }));
    const tool = (status: ToolEvent['status'], name: string) =>
      act(() => onTool({ status, agent: 'products', tool: name, at: 0, seconds: null }));

    tool('start', 'search_savings');
    tool('done', 'search_savings');
    tool('start', 'get_saving_conditions');

    // 도구는 기본으로 접혀 있고 개수만 보인다. 함수 이름 대신 역할 이름
    const more = screen.getByText(/도구/, { selector: 'summary' }).closest('details')!;
    expect(more).not.toHaveAttribute('open');
    expect(more.querySelector('summary')).toHaveTextContent('도구 2개');
    await userEvent.click(more.querySelector('summary')!);
    expect(more).toHaveAttribute('open');
    const list = screen.getByRole('list', { name: '상품 비교가 부른 MCP 도구' });
    expect(within(list).getByText('적금 상품 검색')).toHaveAttribute('data-status', 'done');
    expect(within(list).getByText('우대 조건 확인')).toHaveAttribute('data-status', 'start');
    expect(list).not.toHaveTextContent(/search_savings|get_saving_conditions/);
  });

  it('정보 제공용·합성 데이터 안내는 첫 화면부터, 예전 스냅샷을 보여 줄 때도 항상 보인다', async () => {
    const old = { ...PLAN, guardrail: { ...PLAN.guardrail, disclaimers: ['예전 문구'] } };
    vi.spyOn(planApi, 'streamPlan').mockResolvedValue(old);
    render(<App />);

    expect(screen.getByText(/합성 데이터 기반 데모 · 정보 제공용/)).toBeInTheDocument();
    for (const line of REQUIRED_LINES) expect(screen.getByText(line)).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /은별/ }));
    await screen.findByText('예전 문구');
    for (const line of REQUIRED_LINES) expect(screen.getByText(line)).toBeInTheDocument();
  });

  it('직접 입력: 지출 정보가 없어도 소득 절반을 가정해 사람 결과처럼 네 단계와 계획까지', async () => {
    let respond: (plan: QuickPlan) => void = () => {};
    const stream = vi
      .spyOn(planApi, 'streamQuickPlan')
      .mockImplementation(() => new Promise((resolve) => (respond = resolve)));
    render(<App />);

    await userEvent.click(screen.getByRole('button', { name: /내 조건으로 해 보기/ }));
    const income = screen.getByLabelText('월 소득 (세후, 만 원)');
    await userEvent.clear(income);
    await userEvent.type(income, '240');
    await userEvent.selectOptions(screen.getByLabelText('사는 곳'), '서귀포시');
    await userEvent.selectOptions(screen.getByLabelText('주거 형태'), '전세');
    await userEvent.selectOptions(screen.getByLabelText('가구원 수 (본인 포함)'), '2');
    await userEvent.selectOptions(screen.getByLabelText('회사 소재지'), '서귀포시');
    await userEvent.click(screen.getByRole('button', { name: '지출 점검부터 계획까지 만들기' }));

    expect(stream).toHaveBeenCalledWith(
      {
        age: 27,
        region: '서귀포시',
        monthly_income: 2_400_000,
        goal_amount: 6_000_000,
        goal_months: 12,
        housing: '전세',
        marital_status: '미혼',
        household_size: 2,
        // 혜택의 '도내 중소기업 재직' 조건 판정용 (부스에서 바로 쓰게 미리 채워 둔 값)
        employment_type: '정규직',
        company_size: '중소기업',
        workplace_region: '서귀포시',
        // 지출 정보는 '넣지 않음'이 기본
        transactions: null,
        period_start: null,
        period_end: null,
        category_spending: null,
        fixed_costs: [],
        enrolled_savings: [],
        other_savings_monthly: 0,
      },
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
    // 지출 정보가 없어도 사람 결과와 같은 여섯 에이전트가 돈다
    const agents = screen.getByRole('list', { name: '에이전트 진행 상황' });
    expect(within(agents).getByText(/지출 분석/)).toBeInTheDocument();
    expect(within(agents).getByText(/플래너/)).toBeInTheDocument();
    expect(screen.getByText(/소득의 절반을 모은다고 가정해요/)).toBeInTheDocument();
    expect(window.location.search).toBe('?mode=quick');

    respond(QUICK_NONE);
    await waitFor(() => expect(document.querySelector('.pending')).toBeNull());
    for (const name of ['1. 지출 점검', '2. 혜택 찾기', '3. 적금 시작', '4. 이번 달 계획']) {
      expect(screen.getByRole('heading', { name })).toBeInTheDocument();
    }
    expect(screen.getByText(QUICK_NONE.assumptions[0])).toBeInTheDocument();
    expect(screen.getByText('저축 여력 (가정)')).toBeInTheDocument();
    expect(screen.getByText(/지출 정보가 없어 새는 돈은 찾지 않았어요/)).toBeInTheDocument();

    // 사람 결과와 같은 화면: 입력 폼 대신 입력한 조건 · 요약 · 단계(네 칸)
    expect(
      screen.queryByRole('button', { name: '지출 점검부터 계획까지 만들기' }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByText(
        /27세 · 서귀포시 · 월 소득 240만 원 · 전세 · 미혼 · 2인 가구 · 서귀포시 중소기업 정규직/,
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: /^계획대로 모으면/ })).toBeInTheDocument();
    const steps = screen.getByRole('navigation', { name: '오름 단계' });
    expect(within(steps).getAllByRole('link')).toHaveLength(4);

    // 조건 바꾸기: 직전에 넣은 값이 그대로 남은 폼으로 돌아간다
    await userEvent.click(screen.getByRole('button', { name: '조건 바꾸기' }));
    expect(screen.getByLabelText('월 소득 (세후, 만 원)')).toHaveValue(240);
    expect(screen.getByLabelText('주거 형태')).toHaveValue('전세');
    expect(screen.getByLabelText('회사 소재지')).toHaveValue('서귀포시');

    // 회사에 다니지 않으면 회사 규모·소재지는 묻지 않는다
    await userEvent.selectOptions(screen.getByLabelText('고용 형태'), '학생');
    expect(screen.queryByLabelText('회사 규모')).not.toBeInTheDocument();
  });

  it('직접 입력: 항목별 지출을 넣으면 사람 결과처럼 네 단계와 계획까지 보여 준다', async () => {
    let respond: (plan: QuickPlan) => void = () => {};
    const stream = vi
      .spyOn(planApi, 'streamQuickPlan')
      .mockImplementation(() => new Promise((resolve) => (respond = resolve)));
    render(<App />);

    await userEvent.click(screen.getByRole('button', { name: /내 조건으로 해 보기/ }));
    expect(screen.getByRole('button', { name: '지출 점검부터 계획까지 만들기' })).toBeEnabled();
    await userEvent.click(screen.getByRole('radio', { name: '항목별로 입력' }));
    const submit = screen.getByRole('button', { name: '지출 점검부터 계획까지 만들기' });
    expect(submit).toBeDisabled(); // 한 항목 이상 넣어야
    await userEvent.type(screen.getByLabelText('주거 (월세·관리비·공과금)'), '50');
    await userEvent.type(screen.getByLabelText('식비 (외식·배달·장보기)'), '40');
    await userEvent.click(submit);

    expect(stream).toHaveBeenCalledWith(
      expect.objectContaining({
        transactions: null,
        category_spending: [
          { category: '주거', monthly_amount: 500_000 },
          { category: '식비', monthly_amount: 400_000 },
        ],
      }),
      expect.anything(),
    );
    // 진행 중: 여섯 에이전트 모두 (혜택·적금만이 아니라)
    expect(screen.getByRole('status')).toHaveTextContent('에이전트 여섯');

    respond(QUICK_FULL);
    // 진행 중에도 같은 제목의 결과 자리 카드가 있으니, 자리 카드가 모두 결과로 바뀔 때까지 기다린다
    await waitFor(() => expect(document.querySelector('.pending')).toBeNull());
    for (const name of ['1. 지출 점검', '2. 혜택 찾기', '3. 적금 시작', '4. 이번 달 계획']) {
      expect(screen.getByRole('heading', { name })).toBeInTheDocument();
    }
    expect(screen.getByText(/항목별 지출만 넣어 새는 돈은 찾지 않았어요/)).toBeInTheDocument();
    expect(
      screen.getByText('입력한 항목별 한 달 지출로 저축 여력을 계산했어요.'),
    ).toBeInTheDocument();
    expect(screen.getByText(/항목별 지출 직접 입력/)).toBeInTheDocument(); // 입력한 조건 줄
    // 요약 카드는 'OO님,' 없이
    expect(screen.getByRole('heading', { name: /^계획대로 모으면/ })).toBeInTheDocument();

    // 조건 바꾸기로 돌아오면 고른 지출 정보가 남아 있다
    await userEvent.click(screen.getByRole('button', { name: '조건 바꾸기' }));
    expect(screen.getByRole('radio', { name: '항목별로 입력' })).toBeChecked();
    expect(screen.getByLabelText('주거 (월세·관리비·공과금)')).toHaveValue(50);
  });

  it('직접 입력: 거래 내역의 적금·저축 이체 월평균으로 그 밖의 적금을 미리 채우고 보낸다', async () => {
    vi.spyOn(planApi, 'uploadStatements').mockResolvedValue({
      files: ['bank.xls'],
      period_start: '2026-11-02',
      period_end: '2026-12-02',
      months: 1,
      transactions: [
        {
          tx_id: 's0001',
          tx_at: '2026-11-03T12:00:00',
          time_known: true,
          amount: 9_000,
          merchant: '동네 식당',
          category: '식비',
          subcategory: '외식',
          payment_method: '체크카드',
          is_recurring: false,
        },
      ],
      time_known: true,
      skipped_count: 2,
      ai_classified_count: 0,
      monthly_spending: 9_000,
      categories: [{ category: '식비', monthly_amount: 9_000, share: 1 }],
      saving_transfers_monthly: 300_000,
      bank_included: true,
      detected_savings: [],
      set_aside: [],
    });
    const stream = vi.spyOn(planApi, 'streamQuickPlan').mockReturnValue(new Promise(() => {}));
    render(<App />);

    await userEvent.click(screen.getByRole('button', { name: /내 조건으로 해 보기/ }));
    await userEvent.click(screen.getByRole('radio', { name: '거래 내역 파일' }));
    await userEvent.upload(screen.getByLabelText('파일 고르기'), new File(['x'], 'bank.xls'));

    const other = await screen.findByLabelText('그 밖의 적금·저축 (월 합계, 만 원)');
    await waitFor(() => expect(other).toHaveValue(30));
    expect(screen.getByText(/적금이라고 고른 이체 포함\) 월평균으로 채웠어요/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: '지출 점검부터 계획까지 만들기' }));
    expect(stream).toHaveBeenCalledWith(
      expect.objectContaining({ other_savings_monthly: 300_000, period_start: '2026-11-02' }),
      expect.anything(),
    );
  });

  it('직접 입력: 필수 항목만 펼쳐 두고 나머지는 접어 두며, 항목별 지출은 합계와 남는 돈을 바로 보여 준다', async () => {
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: /내 조건으로 해 보기/ }));

    // 필수 다섯 칸은 바로 보이고, 생활·직장과 지출·적금은 접혀 있다
    for (const label of [
      '나이 (만)',
      '사는 곳',
      '월 소득 (세후, 만 원)',
      '목표 금액 (만 원)',
      '목표 기간',
    ]) {
      expect(screen.getByLabelText(label)).toBeVisible();
    }
    const life = screen.getByText('생활·직장 정보 더 넣기').closest('details')!;
    const spend = screen.getByText('지출·적금 정보 더 넣기').closest('details')!;
    expect(life).not.toHaveAttribute('open');
    expect(spend).not.toHaveAttribute('open');

    await userEvent.click(screen.getByText('지출·적금 정보 더 넣기'));
    expect(spend).toHaveAttribute('open');
    await userEvent.click(screen.getByRole('radio', { name: '항목별로 입력' }));
    const income = screen.getByLabelText('월 소득 (세후, 만 원)');
    await userEvent.clear(income);
    await userEvent.type(income, '250');
    await userEvent.type(screen.getByLabelText('주거 (월세·관리비·공과금)'), '60');
    await userEvent.type(screen.getByLabelText('식비 (외식·배달·장보기)'), '45');

    const total = screen.getByText(/지출 합계/).closest('p')!;
    expect(total).toHaveTextContent('지출 합계 105만 원');
    expect(total).toHaveTextContent('남는 돈 145만 원');

    // 넣고 있는 적금은 남는 돈에서 뺀다
    await userEvent.type(screen.getByLabelText('그 밖의 적금·저축 (월 합계, 만 원)'), '20');
    expect(total).toHaveTextContent('남는 돈 125만 원 (넣고 있는 적금 빼고)');

    // 소득보다 많이 쓰면 모자란 돈
    await userEvent.type(screen.getByLabelText('쇼핑'), '200');
    expect(total).toHaveTextContent('모자란 돈 75만 원');
  });

  it('탐나는전으로 결제하면 돌려받는 금액을 지출 점검에 보여 준다', async () => {
    const local = {
      name: '탐나는전',
      estimated: false,
      reduced_by_cuts: 0,
      eligible_monthly_spending: 182_800,
      items: [
        { subcategory: '외식', monthly_amount: 137_400 },
        { subcategory: '커피', monthly_amount: 45_400 },
      ],
      reward_rate: 0.1,
      monthly_payment_cap: 2_000_000,
      monthly_saving: 18_280,
      policy_note: '12월 한 달 월 결제 200만 원까지 10% 적립 (한도 2배)',
      source: '제주특별자치도',
      source_links: [
        {
          title: "제주의소리 · 12월 한달간 제주 '탐나는전' 포인트 적립 2배 확대",
          date: '2026-12-01',
          url: 'https://www.jejusori.net/news/articleView.html?idxno=508843',
        },
      ],
    };
    vi.spyOn(planApi, 'streamPlan').mockResolvedValue({
      ...PLAN,
      spending: { ...PLAN.spending, local_currency: local },
    });
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: /은별/ }));

    expect(await screen.findByText('매달 1만 8,280원 돌려받아요')).toBeInTheDocument();
    expect(screen.getByText(/외식 13만 7,400원 · 카페 4만 5,400원/)).toBeInTheDocument();
    expect(screen.getByText(/12월 한 달 월 결제 200만 원까지/)).toBeInTheDocument();
    const sources = screen.getByRole('list', { name: '탐나는전 정책 근거' });
    expect(within(sources).getByRole('link', { name: /포인트 적립 2배 확대/ })).toHaveAttribute(
      'href',
      'https://www.jejusori.net/news/articleView.html?idxno=508843',
    );
  });

  it('적금 월 납입액의 근거, 계획의 목표 금액·총 개월, 자격 확인 전 혜택은 조건부로 보여 준다', async () => {
    const plan: UserPlan = {
      ...PLAN,
      products: {
        ...PLAN.products,
        deposit_basis: {
          capacity_label: '저축 여력',
          savings_capacity: 532_800,
          reducible: 87_000,
          possible: 619_800,
          needed: 1_250_000,
          deposit: 610_000,
          limited_by: 'capacity',
        },
      },
      plan: {
        ...PLAN_NO_LOAN,
        goal: { description: '2년 뒤 전세 보증금', target_amount: 30_000_000, months: 24 },
        achieves_goal: false,
        months_to_goal: 49,
        monthly_gain: 0, // 자격 확인 전 혜택만 있으면 백엔드 합계는 0
        actions: [
          {
            order: 1,
            action_type: 'apply_benefit',
            title: '청년월세 지원 자격 확인하고 신청하기',
            detail: '자격을 확인하고 신청하세요.',
            monthly_impact: 200_000,
            ref_id: 'b1',
            basis: '',
            conditional: true,
          },
        ],
      },
    };
    vi.spyOn(planApi, 'streamPlan').mockResolvedValue(plan);
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: /은별/ }));

    expect(
      await screen.findByText(
        /저축 여력 53만 2,800원 \+ 새는 돈 줄이면 8만 7,000원 = 61만 9,800원 → 만 원 단위로 61만 원/,
      ),
    ).toBeInTheDocument();
    const planSection = screen.getByRole('region', { name: '4. 이번 달 계획' });
    expect(within(planSection).getByText('3,000만 원')).toBeInTheDocument();
    expect(within(planSection).getByText('총 49개월')).toBeInTheDocument();
    const amount = planSection.querySelector('.actions__amount')!;
    expect(amount).toHaveTextContent('자격 충족 시');
    expect(amount).toHaveTextContent('월 20만 원');
    // 자격 확인 전 혜택만 있으면 '아끼거나 돌려받아요' 합계는 없다 (백엔드 monthly_gain 0)
    expect(planSection.querySelector('.actions__total')).toBeNull();
  });

  it('이번 달 할 일: 체크하면 흐리게, 긴 설명은 두 줄로 줄이고 펼치기, 맨 아래 합계', async () => {
    const long =
      '월급이 들어오면 먼저 적금으로 빠지게 자동이체를 걸고, 남은 돈으로 한 달을 지내 보세요. 만기까지 유지하면 우대 금리를 받아요.';
    vi.spyOn(planApi, 'streamPlan').mockResolvedValue({
      ...PLAN,
      plan: {
        ...PLAN.plan,
        monthly_gain: 87_000,
        actions: [{ ...PLAN.plan.actions[0], detail: long }, ...PLAN.plan.actions.slice(1)],
      },
    });
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: /은별/ }));

    const list = await screen.findByRole('list', { name: '이번 달 할 일' });
    const first = list.querySelector('.actions__item')!;
    expect(first.querySelector('.actions__icon')).not.toBeNull();
    const detail = first.querySelector('.actions__detail')!;
    expect(detail).toHaveAttribute('data-clamped', 'true');
    await userEvent.click(within(first as HTMLElement).getByRole('button', { name: '더 보기' }));
    expect(detail).toHaveAttribute('data-clamped', 'false');

    await userEvent.click(within(first as HTMLElement).getByRole('checkbox'));
    expect(first).toHaveAttribute('data-done', 'true');

    expect(screen.getByText(/이번 달 실천하면 매달/)).toHaveTextContent(
      '이번 달 실천하면 매달 8만 7,000원을 아끼거나 돌려받아요',
    );
  });

  it('데모 모드(?demo=1)는 페르소나를 바꿔도 유지하고 결과에 데모 안내를 붙인다', async () => {
    window.history.replaceState(null, '', '/?demo=1');
    const stream = vi.spyOn(planApi, 'streamPlan').mockResolvedValue({ ...PLAN, source: 'demo' });
    render(<App />);

    await userEvent.click(screen.getByRole('button', { name: /은별/ }));

    expect(stream).toHaveBeenCalledWith('u002', expect.objectContaining({ demo: true }));
    expect(await screen.findByText(/데모 모드: 미리 만들어 둔 결과/)).toBeInTheDocument();
    expect(window.location.search).toContain('demo=1');
  });

  it('적금 비교 표에 제주 지역은행과 지방은행 비대면 가입을 표시한다', async () => {
    const [first, second, ...rest] = PLAN.products.candidates;
    vi.spyOn(planApi, 'streamPlan').mockResolvedValue({
      ...PLAN,
      products: {
        ...PLAN.products,
        candidates: [
          { ...first, bank_name: '제주은행', bank_kind: 'jeju', online_signup: true },
          { ...second, bank_name: '경남은행', bank_kind: 'regional', online_signup: true },
          ...rest,
        ],
      },
    });
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: /은별/ }));

    expect(await screen.findByText('제주 지역은행')).toBeInTheDocument();
    expect(screen.getAllByText('지방은행 · 비대면 가입').length).toBeGreaterThan(0);
  });

  it('페르소나를 고르면 진행 영역으로, 결과가 오면 요약으로 스크롤하고 카드는 칩으로 접는다', async () => {
    // jsdom 에는 scrollIntoView 가 없어 직접 넣고, 끝나면 지운다
    const scroll = vi.fn();
    Element.prototype.scrollIntoView = scroll;
    onTestFinished(() => {
      delete (Element.prototype as Partial<Element>).scrollIntoView;
    });
    let respond: (plan: UserPlan) => void = () => {};
    vi.spyOn(planApi, 'streamPlan').mockImplementation(
      () => new Promise((resolve) => (respond = resolve)),
    );
    render(<App />);
    expect(screen.getByRole('heading', { name: '누구의 한 달을 볼까요' })).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /은별/ }));

    // 스크롤은 화면이 바뀐 뒤 effect 에서 부르므로, DOM 보다 조금 늦을 수 있어 기다린다
    await waitFor(() => expect(scroll).toHaveBeenCalledTimes(1));
    expect(
      screen.queryByRole('heading', { name: '누구의 한 달을 볼까요' }),
    ).not.toBeInTheDocument();
    const chips = screen.getByRole('navigation', { name: '다른 사람 보기' });
    expect(within(chips).getByRole('button', { name: /은별/ })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    act(() => respond(PLAN));
    await screen.findByRole('heading', { name: /은별님/ });
    await waitFor(() => expect(scroll).toHaveBeenCalledTimes(2));
  });

  it('결과 맨 위에 지금 속도와 계획대로 했을 때 목표까지 개월을 한 줄로 보여 준다', async () => {
    vi.spyOn(planApi, 'streamPlan').mockResolvedValue({
      ...PLAN,
      plan: {
        ...PLAN_NO_LOAN,
        current_monthly_saving: 532_800,
        current_pace_months: 57,
        months_to_goal: 49,
        achieves_goal: false,
        loan_option: null,
      },
    });
    render(<App />);

    await userEvent.click(screen.getByRole('button', { name: /은별/ }));

    expect(
      await screen.findByRole('heading', {
        name: '은별님, 지금 속도면 57개월 → 새는 돈 줄이고 적금 들면 49개월',
      }),
    ).toBeInTheDocument();
    const pace = screen.getByLabelText('목표까지 걸리는 기간 비교');
    expect(pace).toHaveTextContent('지금 속도 매달 53만 2,800원33개월 늦음57개월');
    // 목표선을 넘는 오름은 기간 밖이라고 글자로도 알린다 (높이가 좋은 뜻으로 읽히지 않게)
    expect(pace).toHaveTextContent('25개월 늦음49개월');
    expect(
      [...pace.querySelectorAll('.hills__item')].map((el) =>
        el.querySelector('.hills__hill--over') ? 'over' : 'within',
      ),
    ).toEqual(['over', 'over']);
    expect(screen.getByText('계획대로 하면 목표 24개월보다 25개월 늦어요')).toBeInTheDocument();
  });

  it('대출보증 시나리오면 요약·계획 카드·적금이 모두 직접 모을 돈 기준으로 맞는다', async () => {
    // 픽스처(은별 스냅샷): 보증금 3,000만 원 = 대출 2,400만 원 + 직접 모을 600만 원 (12개월)
    const loan = PLAN.plan.loan_option!;
    expect(loan).toMatchObject({ loan_amount: 24_000_000, own_amount: 6_000_000 });
    vi.spyOn(planApi, 'streamPlan').mockResolvedValue(PLAN);
    render(<App />);

    await userEvent.click(screen.getByRole('button', { name: /은별/ }));

    expect(
      await screen.findByRole('heading', {
        name: `은별님, 대출보증을 쓰면 직접 모을 600만 원은 ${loan.months_to_own}개월이면 모여요`,
      }),
    ).toBeInTheDocument();
    expect(screen.getByText(/2년 뒤 전세 보증금 마련 · 목표/)).toHaveTextContent('3,000만 원');
    const pace = screen.getByLabelText('목표까지 걸리는 기간 비교');
    expect(pace).toHaveTextContent(
      `적금만 (대출 없이) 보증금 3,000만 원${(loan.months_without_loan ?? 0) - 24}개월 늦음${loan.months_without_loan}개월`,
    );
    expect(pace).toHaveTextContent(
      `대출보증 + 적금 직접 모을 돈 600만 원 · 매달 ${formatWon(PLAN.plan.monthly_saving_target)}기간 안${loan.months_to_own}개월`,
    );
    expect(
      screen.getByText(
        `대출보증 없이 적금만 하면 목표 24개월보다 ${(loan.months_without_loan ?? 0) - 24}개월 늦어요`,
      ),
    ).toBeInTheDocument();
    expect(screen.getByText(/대출은 갚아야 하는 돈이에요/)).toBeInTheDocument();
    // 오름 높이 비교: 목표 24개월 점선 안쪽에 들어오는 건 대출보증 + 적금뿐
    expect(screen.getByText('목표 24개월').closest('.hills__goal')).not.toBeNull();
    expect(
      [...pace.querySelectorAll('.hills__item')].map((el) => el.getAttribute('data-within')),
    ).toEqual(['false', 'false', 'true']);
    // 한 줄 결론은 핵심 숫자만 귤색 강조
    const title = screen.getByRole('heading', { name: /은별님, 대출보증을 쓰면/ });
    expect([...title.querySelectorAll('.headline__num')].map((el) => el.textContent)).toEqual([
      '600만 원',
      `${loan.months_to_own}개월`,
    ]);

    // 계획 카드: 목표는 직접 모을 돈, 기간 안에 달성 (예전처럼 '총 49개월'이 메인이 아님)
    const planSection = screen.getByRole('region', { name: '4. 이번 달 계획' });
    expect(within(planSection).getByText('직접 모을 돈')).toBeInTheDocument();
    expect(within(planSection).getByText(/^보증금 3,000만 원 중 ·/)).toBeInTheDocument();
    expect(within(planSection).getByText('기간 안에 달성')).toBeInTheDocument();
    expect(within(planSection).queryByText(/^총 \d+개월$/)).not.toBeInTheDocument();

    // 적금도 같은 기간
    const savings = screen.getByRole('region', { name: '3. 적금 시작' });
    expect(
      within(savings).getAllByText(new RegExp(`· ${loan.months_to_own}\\s*개월`)).length,
    ).toBeGreaterThan(0);
  });

  it('오름 그래프가 없으면(지금 속도로도 기간 안) 요약 카드에 청년미래적금 비교를 올린다', async () => {
    const policy = PLAN.products.policy_option!;
    vi.spyOn(planApi, 'streamPlan').mockResolvedValue({
      ...PLAN,
      plan: {
        ...PLAN_NO_LOAN,
        projected_amount: PLAN.goal.target_amount,
        achieves_goal: true,
        months_to_goal: PLAN.goal.months,
        current_pace_months: 8, // 지금 속도가 더 빠르다 → 오름 비교 없음
      },
    });
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: /은별/ }));

    const headline = (await screen.findByRole('heading', { name: /계획대로 모으면/ })).closest(
      'section',
    )!;
    expect(within(headline).queryByLabelText('목표까지 걸리는 기간 비교')).toBeNull();
    expect(headline.querySelector('.headline__policy-extra')).toHaveTextContent(
      `정부가 보태 주니 ${formatWon(policy.extra_amount)} 더 많아요`,
    );
    expect(headline.querySelector('.headline__policy-lead')).toHaveTextContent(
      '다음 모집 때 들 수 있는 청년미래적금과 비교하면',
    );
    expect(headline.querySelectorAll('.maturity__bar')).toHaveLength(2);
  });

  it('지금 속도로 못 닿으면 10년 넘게, 기간 안에 닿으면 달성 예상으로 요약한다', async () => {
    const stream = vi.spyOn(planApi, 'streamPlan').mockResolvedValue({
      ...PLAN,
      plan: {
        ...PLAN_NO_LOAN,
        current_pace_months: null,
        months_to_goal: 49,
        achieves_goal: false,
        loan_option: null,
      },
    });
    const { unmount } = render(<App />);
    await userEvent.click(screen.getByRole('button', { name: /은별/ }));
    expect(
      await screen.findByRole('heading', { name: /지금 속도면 10년 넘게 → .* 49개월/ }),
    ).toBeInTheDocument();
    unmount();

    window.history.replaceState(null, '', '/');
    stream.mockResolvedValue({
      ...PLAN,
      plan: {
        ...PLAN_NO_LOAN,
        projected_amount: PLAN.goal.target_amount,
        achieves_goal: true,
        months_to_goal: PLAN.goal.months,
        current_pace_months: 8, // 지금 속도가 더 빠르면 비교하지 않는다
      },
    });
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: /은별/ }));
    expect(
      await screen.findByRole('heading', {
        name: `은별님, 계획대로 모으면 ${PLAN.goal.months}개월 안에 목표에 닿을 것으로 예상돼요`,
      }),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText('목표까지 걸리는 기간 비교')).not.toBeInTheDocument();
    expect(screen.queryByText(/개월 늦어요/)).not.toBeInTheDocument();
  });

  it('계획대로 해도 10년 안에 못 닿으면 목표 기간 안에 닿지 않는다고 알린다', async () => {
    vi.spyOn(planApi, 'streamPlan').mockResolvedValue({
      ...PLAN,
      plan: {
        ...PLAN_NO_LOAN,
        current_pace_months: null,
        months_to_goal: null,
        achieves_goal: false,
        loan_option: null,
      },
    });
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: /은별/ }));

    expect(
      await screen.findByText('계획대로 하면 목표 24개월 안에 닿지 않고 10년 넘게 걸려요'),
    ).toBeInTheDocument();
  });

  it('지출·혜택·적금은 끝나는 대로 먼저 보여 주고 최종 결과가 오면 바꾼다', async () => {
    let onPartial: (e: PartialResult) => void = () => {};
    let respond: (plan: UserPlan) => void = () => {};
    vi.spyOn(planApi, 'streamPlan').mockImplementation((_id, options) => {
      onPartial = options?.onPartial ?? onPartial;
      return new Promise((resolve) => (respond = resolve));
    });
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: /은별/ }));
    // 처음부터 네 단계 결과 자리를 둔다 (결과가 오면 그 자리에 바뀌어 들어간다)
    const pending = () =>
      [...document.querySelectorAll('.pending')].map((el) => el.querySelector('h2')!.textContent);
    expect(pending()).toEqual(['1. 지출 점검', '2. 혜택 찾기', '3. 적금 시작', '4. 이번 달 계획']);
    expect(screen.getAllByText('기다리는 중').length).toBeGreaterThan(0);

    act(() => onPartial({ section: 'benefits', data: PLAN.benefits }));
    expect(pending()).toEqual(['1. 지출 점검', '3. 적금 시작', '4. 이번 달 계획']);
    act(() => onPartial({ section: 'products', data: PLAN.products }));

    expect(screen.getByRole('heading', { name: '2. 혜택 찾기' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: '3. 적금 시작' })).toBeInTheDocument();
    // 아직 안 끝난 지출 점검은 결과 대신 자리 카드
    expect(
      screen.getByRole('heading', { name: '1. 지출 점검' }).closest('.pending'),
    ).not.toBeNull();
    // 결과 순서는 자리 순서 그대로 (1 → 2 → 3 → 4)
    const titles = [...document.querySelectorAll('.result__main h2')].map((h) => h.textContent);
    expect(titles).toEqual(['1. 지출 점검', '2. 혜택 찾기', '3. 적금 시작', '4. 이번 달 계획']);
    expect(screen.getByText(/끝난 단계부터 이 자리에 먼저 보여 드려요/)).toBeInTheDocument();
    expect(screen.getByRole('status')).toBeInTheDocument(); // 아직 진행 중

    respond(PLAN);
    await waitFor(() => expect(document.querySelector('.pending')).toBeNull());
    expect(screen.getByRole('heading', { name: '4. 이번 달 계획' })).toBeInTheDocument();
    expect(screen.queryByText(/끝난 단계부터 이 자리에 먼저 보여 드려요/)).not.toBeInTheDocument();
  });

  it('카테고리별 지출은 가로 막대, 계획은 목표 대비 예상 금액 막대로 보여 준다', async () => {
    vi.spyOn(planApi, 'streamPlan').mockResolvedValue(PLAN);
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: /은별/ }));

    const bars = await screen.findByRole('list', { name: '카테고리별 월평균 지출' });
    const first = PLAN.spending.category_breakdown[0];
    expect(within(bars).getAllByRole('listitem')).toHaveLength(
      PLAN.spending.category_breakdown.length,
    );
    expect(within(bars).getAllByRole('listitem')[0]).toHaveTextContent(first.category);
    expect(screen.getByText(`${PLAN.plan.goal.months}개월 뒤 예상`)).toBeInTheDocument();
  });
});
