import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { App } from './App';
import { ApiError } from './api/client';
import * as planApi from './api/plan';
import type { UserPlan } from './api/types';
import fixture from './test/fixtures/plan-u002.json';

const PLAN = fixture as unknown as UserPlan;

describe('App', () => {
  beforeEach(() => {
    window.history.replaceState(null, '', '/');
  });
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('페르소나를 고르면 로딩 후 네 단계 결과를 보여 준다', async () => {
    let respond: (plan: UserPlan) => void = () => {};
    const fetchPlan = vi
      .spyOn(planApi, 'fetchPlan')
      .mockImplementation(() => new Promise((resolve) => (respond = resolve)));
    render(<App />);

    await userEvent.click(screen.getByRole('button', { name: /은별/ }));

    expect(screen.getByRole('status')).toHaveTextContent('보통 10~20초');
    expect(fetchPlan).toHaveBeenCalledWith('u002', expect.any(AbortSignal));
    respond(PLAN);
    for (const name of ['1. 지출 점검', '2. 혜택 찾기', '3. 적금 시작', '4. 이번 달 계획']) {
      expect(await screen.findByRole('heading', { name })).toBeInTheDocument();
    }
    expect(window.location.search).toBe('?user=u002');
  });

  it('숫자는 백엔드 값을 같은 표기로 보여 준다', async () => {
    vi.spyOn(planApi, 'fetchPlan').mockResolvedValue(PLAN);
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: /은별/ }));

    const plan = await screen.findByRole('region', { name: '4. 이번 달 계획' });
    expect(within(plan).getByText('61만 원')).toBeInTheDocument(); // 매달 모을 돈
    expect(within(plan).getByText(PLAN.plan.summary)).toBeInTheDocument(); // 문장은 그대로
  });

  it('혜택은 자격별로 나눠 보여 준다', async () => {
    vi.spyOn(planApi, 'fetchPlan').mockResolvedValue(PLAN);
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: /은별/ }));

    const benefits = await screen.findByRole('region', { name: '2. 혜택 찾기' });
    expect(within(benefits).getByRole('heading', { name: /확인이 필요해요/ })).toBeInTheDocument();
    expect(within(benefits).getByText('청년 전월세 대출보증')).toBeInTheDocument();
  });

  it('오류가 나면 메시지와 다시 시도 버튼을 보여 준다', async () => {
    const fetchPlan = vi
      .spyOn(planApi, 'fetchPlan')
      .mockRejectedValueOnce(new ApiError(502, 'bad gateway'))
      .mockResolvedValueOnce(PLAN);
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: /하늘/ }));

    expect(await screen.findByRole('alert')).toHaveTextContent('계획을 만드는 중 문제가 생겼어요');
    await userEvent.click(screen.getByRole('button', { name: '다시 시도' }));

    expect(await screen.findByRole('heading', { name: '1. 지출 점검' })).toBeInTheDocument();
    expect(fetchPlan).toHaveBeenCalledTimes(2);
  });

  it('?user= 로 열면 그 페르소나를 바로 불러온다', async () => {
    window.history.replaceState(null, '', '/?user=u003');
    const fetchPlan = vi.spyOn(planApi, 'fetchPlan').mockResolvedValue(PLAN);
    render(<App />);

    expect(screen.getByRole('button', { name: /바다/ })).toHaveAttribute('aria-pressed', 'true');
    await screen.findByRole('heading', { name: '1. 지출 점검' });
    expect(fetchPlan).toHaveBeenCalledWith('u003', expect.any(AbortSignal));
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
    vi.spyOn(planApi, 'fetchPlan').mockResolvedValue(blocked);
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: /은별/ }));

    expect(await screen.findByRole('alert')).toHaveTextContent('이번 계획은 보여 드리지 않아요');
    expect(screen.queryByRole('heading', { name: '4. 이번 달 계획' })).not.toBeInTheDocument();
  });

  it('고지 문구는 가드레일 결과를 쓴다', async () => {
    vi.spyOn(planApi, 'fetchPlan').mockResolvedValue(PLAN);
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: /은별/ }));
    await screen.findByRole('heading', { name: '1. 지출 점검' });

    for (const line of PLAN.guardrail.disclaimers ?? []) {
      expect(screen.getByText(line)).toBeInTheDocument();
    }
  });
});
