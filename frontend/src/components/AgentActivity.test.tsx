import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { StepTiming } from '../api/types';
import { quickAgentDetails } from '../lib/agents';
import { AgentActivity, AgentSummary } from './AgentActivity';

const step = (agent: StepTiming['agent'], seconds: number): StepTiming => ({
  agent,
  step: agent,
  started_at: 1,
  seconds,
  fallback: false,
});

describe('AgentSummary', () => {
  it('지출 정보 없는 직접 입력은 실제로 돈 혜택·적금만, 계획이 아니라 추천이라고 쓴다', () => {
    render(
      <AgentSummary
        steps={[step('benefits', 8), step('products', 7)]}
        totalSeconds={9}
        toolCount={6}
      />,
    );

    const summary = screen.getByText(/만에/);
    expect(summary).toHaveTextContent('9.0초 만에 혜택·적금 추천을 만들었어요.');
    expect(summary).toHaveTextContent('혜택·적금을 동시에 분석해, 하나씩 차례로 했다면');
    expect(summary).not.toHaveTextContent('지출');
  });

  it('여섯 에이전트가 다 돌면 지출·혜택·적금과 계획', () => {
    const steps = [
      step('data', 1),
      step('spending', 6),
      step('benefits', 8),
      step('products', 7),
      step('planner', 4),
      step('guardrail', 3),
    ];
    render(<AgentSummary steps={steps} totalSeconds={16} />);

    const summary = screen.getByText(/만에/);
    expect(summary).toHaveTextContent('16.0초 만에 계획을 만들었어요.');
    expect(summary).toHaveTextContent('지출·혜택·적금을 동시에 분석해');
  });
});

describe('AgentActivity 에이전트 설명', () => {
  const detailOf = (name: string) =>
    screen.getByText(name).closest('.agents__item')!.querySelector('.agents__detail')!.textContent;

  it('사람(합성 데이터)은 프로필·거래 내역 조회와 새는 돈 찾기', () => {
    render(<AgentActivity events={[]} />);

    expect(detailOf('데이터 조회')).toBe('프로필·거래 내역·목표');
    expect(detailOf('지출 분석')).toBe('새는 돈 찾기');
  });

  it('항목별 지출 입력은 입력한 지출 기준 (거래 내역·새는 돈 없음)', () => {
    render(<AgentActivity events={[]} details={quickAgentDetails(false)} />);

    expect(detailOf('데이터 조회')).toBe('입력한 조건·지출 정리');
    expect(detailOf('지출 분석')).toBe('줄일 지출 찾기');
    expect(screen.queryByText(/새는 돈|프로필/)).not.toBeInTheDocument();
  });

  it('거래 내역 파일을 올리면 새는 돈을 찾는다', () => {
    render(<AgentActivity events={[]} details={quickAgentDetails(true)} />);

    expect(detailOf('데이터 조회')).toBe('입력한 조건·거래 내역 정리');
    expect(detailOf('지출 분석')).toBe('새는 돈 찾기');
  });
});
