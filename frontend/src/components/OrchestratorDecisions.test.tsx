import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import type { Decision } from '../api/types';
import { OrchestratorDecisions } from './OrchestratorDecisions';

const DECISIONS: Decision[] = [
  {
    decision_id: 'loan',
    agent: 'planner',
    condition: '목표가 주거 보증금이고 청년 전월세 대출보증 자격이 맞음',
    action:
      '보증금 중 2,400만 원은 대출로 보고, 직접 모을 600만 원으로 계획과 적금 기간을 다시 계산',
    taken: true,
  },
  {
    decision_id: 'fallback',
    agent: null,
    condition: '모든 에이전트가 시간 안에 끝남',
    action: '대체 결과 없이 그대로 씀',
    taken: false,
  },
];

describe('OrchestratorDecisions', () => {
  it('켠 갈래와 건너뛴 갈래를 백엔드 문장 그대로 보여 준다', async () => {
    render(<OrchestratorDecisions decisions={DECISIONS} />);

    await userEvent.click(screen.getByText(/오케스트레이터가 내린 판단 2개 보기/));
    expect(screen.getByText('(켬 1 · 건너뜀 1)')).toBeInTheDocument();
    expect(screen.getByText(/2,400만 원은 대출로 보고/)).toBeInTheDocument();
    expect(screen.getByText('· 플래너')).toBeInTheDocument();
    expect(screen.getByText('건너뜀')).toBeInTheDocument();
  });

  it('예전 결과(판단 기록 없음)는 아무것도 그리지 않는다', () => {
    const { container } = render(<OrchestratorDecisions decisions={undefined} />);

    expect(container).toBeEmptyDOMElement();
  });
});
