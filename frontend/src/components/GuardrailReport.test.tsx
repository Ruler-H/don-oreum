import { render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { GuardrailCheck, GuardrailResult } from '../api/types';
import { GuardrailReport } from './GuardrailReport';

vi.mock('../api/plan', () => ({ checkGuardrailText: vi.fn() }));

const check = (
  rule_id: string,
  group: GuardrailCheck['group'],
  checked: number,
  unit: string,
  status: GuardrailCheck['status'] = 'pass',
): GuardrailCheck => ({ rule_id, group, label: `${rule_id} 확인`, checked, unit, status });

const CHECKS: GuardrailCheck[] = [
  check('TEXT_FORBIDDEN', '표현', 21, '문장'),
  check('TEXT_SECURITIES', '표현', 21, '문장'),
  check('TEXT_ADVICE_LLM', '표현', 21, '문장'),
  check('TEXT_NUMBERS', '숫자', 34, '개'),
  check('NUM_TARGET_FEASIBLE', '숫자', 1, '건'),
  check('NUM_PROJECTION', '숫자', 1, '건'),
  check('REF_EXISTS', '근거·자격', 6, '건'),
  check('BENEFIT_INELIGIBLE', '근거·자격', 1, '건'),
  check('BENEFIT_NEEDS_CHECK', '근거·자격', 1, '건'),
  check('PRIVACY_PII', '개인정보', 21, '문장'),
];

const PASSED: GuardrailResult = {
  verdict: 'pass',
  issues: [],
  disclaimers: [],
  checks: CHECKS,
  fixed: [],
};

describe('GuardrailReport', () => {
  it('점검한 문장·금액·규칙 수를 한 줄로 요약하고 규칙별 결과를 묶음으로 보여 준다', () => {
    render(<GuardrailReport guardrail={PASSED} />);

    expect(screen.getByRole('heading', { name: '가드레일 점검 기록' })).toBeInTheDocument();
    expect(
      screen.getByText(
        /보여 드린 문장 21개와 그 속 금액 34개를 규칙 10개로 점검했어요. 모두 통과했어요./,
      ),
    ).toBeInTheDocument();
    for (const group of ['표현', '숫자', '근거·자격', '개인정보']) {
      expect(screen.getByRole('heading', { name: group })).toBeInTheDocument();
    }
    const numbers = screen.getByText('TEXT_NUMBERS 확인').closest('li')!;
    expect(numbers).toHaveTextContent('통과TEXT_NUMBERS 확인34개');
    expect(numbers).toHaveAttribute('data-status', 'pass');
  });

  it('AI 문장 검사를 건너뛰면 글자로 밝힌다', () => {
    const checks = CHECKS.map((c) =>
      c.rule_id === 'TEXT_ADVICE_LLM' ? { ...c, status: 'skipped' as const } : c,
    );
    render(<GuardrailReport guardrail={{ ...PASSED, checks }} />);

    expect(screen.getByText(/AI 문장 검사는 시간 안에 끝나지 않아 건너뛰고/)).toBeInTheDocument();
    expect(screen.getByText('TEXT_ADVICE_LLM 확인').closest('li')).toHaveTextContent('건너뜀');
  });

  it('고쳐서 다시 점검한 문제를 위치와 규칙으로 보여 준다', () => {
    const fixed = [
      {
        rule_id: 'TEXT_ADVICE_LLM',
        severity: 'error' as const,
        path: 'plan.summary',
        message: '투자 권유: x',
      },
    ];
    render(<GuardrailReport guardrail={{ ...PASSED, fixed }} />);

    const box = screen.getByText(
      /처음 점검에서 걸린 곳을 고쳐 다시 점검하고 통과했어요/,
    ).parentElement!;
    expect(within(box).getByText('실행 계획 문장 · TEXT_ADVICE_LLM 확인')).toBeInTheDocument();
  });

  it('점검 기록이 없던 예전 결과는 그리지 않는다', () => {
    const { container } = render(<GuardrailReport guardrail={{ ...PASSED, checks: [] }} />);
    expect(container).toBeEmptyDOMElement();
  });

  it('문장 속 금액마다 맞춰 본 계산값을 펼쳐 보여 준다', () => {
    render(
      <GuardrailReport
        guardrail={{
          ...PASSED,
          amounts: [
            { amount: '59만 원', source: '적금 비교 · 월 납입액', path: 'plan.summary' },
            { amount: '32만 7,176원', source: '지출 분석 · 저축 여력', path: 'spending.summary' },
          ],
        }}
      />,
    );

    expect(screen.getByText('문장 속 금액 2개를 맞춰 본 계산값 보기')).toBeInTheDocument();
    expect(screen.getByText('✓ 적금 비교 · 월 납입액')).toBeInTheDocument();
  });

  it('고친 문제는 고치기 전·후 문장을 함께 보여 준다', () => {
    render(
      <GuardrailReport
        guardrail={{
          ...PASSED,
          fixed: [
            {
              rule_id: 'TEXT_ADVICE_LLM',
              severity: 'error',
              path: 'plan.summary',
              message: '투자 권유',
              before: '지금 바로 가입하세요.',
              after: '가입을 고려해 보세요.',
            },
          ],
        }}
      />,
    );

    expect(screen.getByText('지금 바로 가입하세요.').tagName).toBe('DEL');
    expect(screen.getByText('가입을 고려해 보세요.').tagName).toBe('INS');
  });
});
