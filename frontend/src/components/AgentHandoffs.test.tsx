import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { Handoff } from '../api/types';
import { AgentHandoffs } from './AgentHandoffs';

const HANDOFFS: Handoff[] = [
  {
    source: 'spending',
    target: 'products',
    label: '저축 여력·줄일 돈',
    detail: '저축 여력 32만 7,176원 + 줄일 돈 27만 1,000원 → 매달 넣을 돈 59만 원',
    fallback: false,
  },
  {
    source: 'benefits',
    target: 'planner',
    label: '혜택 자격 판정',
    detail: '받을 수 있음 4개',
    fallback: true,
  },
  {
    source: 'guardrail',
    target: 'response',
    label: '점검 결과',
    detail: '규칙 10개 통과',
    fallback: false,
  },
];

describe('AgentHandoffs', () => {
  it('에이전트끼리 주고받은 데이터를 백엔드 문장 그대로 접힌 목록으로 보여 준다', () => {
    render(<AgentHandoffs handoffs={HANDOFFS} />);

    expect(screen.getByText('에이전트가 주고받은 데이터 보기')).toBeInTheDocument();
    const items = screen.getAllByRole('listitem');
    expect(items[0]).toHaveTextContent('지출 분석 → 에서 상품 비교 · 저축 여력·줄일 돈');
    expect(items[0]).toHaveTextContent('매달 넣을 돈 59만 원');
    expect(items[1]).toHaveTextContent('기본 결과로 대신');
    expect(items[2]).toHaveTextContent('가드레일 → 에서 화면');
  });

  it('협업 기록이 없는 예전 결과에서는 보이지 않는다', () => {
    const { container } = render(<AgentHandoffs handoffs={[]} />);

    expect(container).toBeEmptyDOMElement();
  });
});
