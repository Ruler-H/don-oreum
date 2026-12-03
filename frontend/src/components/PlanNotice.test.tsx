import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { GuardrailResult } from '../api/types';
import { PlanNotice } from './PlanNotice';

const SKIPPED: Pick<GuardrailResult, 'issues'> = {
  issues: [
    {
      rule_id: 'LLM_CHECK_SKIPPED',
      severity: 'warning',
      path: '*',
      message: 'Gemini 문장 검사가 시간 안에 끝나지 않아 규칙 검사만 적용했습니다.',
    },
  ],
};
const RULES_ONLY =
  /가드레일의 AI 문장 검사가 늦어, 금지 표현·투자상품 언급·숫자 일치는 규칙 검사로 확인했어요/;

describe('PlanNotice', () => {
  it.each([
    [['spending'], '지출 분석은 시간이 오래 걸려 기본 결과로 대신했어요.'],
    [['products'], '상품 비교는 시간이 오래 걸려 기본 결과로 대신했어요.'],
    [['spending', 'planner'], '지출 분석, 플래너는 시간이 오래 걸려 기본 결과로 대신했어요.'],
  ] as const)('대체 안내의 조사는 이름 받침에 맞춘다 (%s)', (degraded, text) => {
    render(<PlanNotice plan={{ source: 'live', degraded: [...degraded] }} />);
    expect(screen.getByRole('status')).toHaveTextContent(text);
  });

  it('정상 결과면 아무것도 보이지 않는다', () => {
    const { container } = render(
      <PlanNotice plan={{ source: 'live', degraded: [], guardrail: { issues: [] } }} />,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it('가드레일이 시간 초과로 대체되면 기본 결과가 아니라 규칙 검사를 했다고 알린다', () => {
    render(<PlanNotice plan={{ source: 'live', degraded: ['guardrail'], guardrail: SKIPPED }} />);

    expect(screen.getByRole('status')).toHaveTextContent(RULES_ONLY);
    expect(screen.queryByText(/기본 결과로 대신/)).not.toBeInTheDocument();
  });

  it('가드레일 안에서 Gemini 검사만 실패해도(대체 아님) 같은 안내를 보인다', () => {
    render(<PlanNotice plan={{ source: 'live', degraded: [], guardrail: SKIPPED }} />);

    expect(screen.getByRole('status')).toHaveTextContent(RULES_ONLY);
  });

  it('다른 에이전트 대체와 가드레일 안내를 따로 보인다', () => {
    render(
      <PlanNotice
        plan={{ source: 'live', degraded: ['guardrail', 'planner'], guardrail: SKIPPED }}
      />,
    );

    const notice = screen.getByRole('status');
    expect(notice).toHaveTextContent('플래너는 시간이 오래 걸려 기본 결과로 대신했어요.');
    expect(notice).not.toHaveTextContent('(는)');
    expect(notice).not.toHaveTextContent('가드레일은');
    expect(notice).toHaveTextContent(RULES_ONLY);
  });
});
