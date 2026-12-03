import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { StepTiming } from '../api/types';
import { AgentSummary } from './AgentActivity';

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
