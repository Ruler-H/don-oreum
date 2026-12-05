import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import type { PlanQuestion } from '../api/types';
import { PlanQuestions } from './PlanQuestions';

const QUESTIONS: PlanQuestion[] = [
  {
    question_id: 'why_amount',
    question: '매달 넣을 돈은 어떻게 정했어요?',
    answer: ['저축 여력은 매달 32만 7,176원이에요.', '그래서 59만 원으로 정했어요.'],
    basis: '적금 비교 · 월 납입액 근거',
  },
  {
    question_id: 'check',
    question: '이 계획은 어떻게 검증했어요?',
    answer: ['가드레일이 규칙 10개로 점검했어요.'],
    basis: '가드레일 · 점검 기록',
  },
];

describe('PlanQuestions', () => {
  it('칩을 누르면 백엔드가 만든 답과 근거를 그대로 보여 주고, 다시 누르면 닫는다', async () => {
    const user = userEvent.setup();
    render(<PlanQuestions questions={QUESTIONS} />);

    const chip = screen.getByRole('button', { name: '매달 넣을 돈은 어떻게 정했어요?' });
    expect(chip).toHaveAttribute('aria-pressed', 'false');
    expect(screen.queryByText(QUESTIONS[0].answer[0])).toBeNull();

    await user.click(chip);
    expect(chip).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByText('저축 여력은 매달 32만 7,176원이에요.')).toBeInTheDocument();
    expect(screen.getByText('근거: 적금 비교 · 월 납입액 근거')).toBeInTheDocument();

    // 다른 질문으로 바꾸면 그 답만
    await user.click(screen.getByRole('button', { name: '이 계획은 어떻게 검증했어요?' }));
    expect(screen.queryByText(QUESTIONS[0].answer[0])).toBeNull();
    expect(screen.getByText('가드레일이 규칙 10개로 점검했어요.')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '이 계획은 어떻게 검증했어요?' }));
    expect(screen.queryByText('가드레일이 규칙 10개로 점검했어요.')).toBeNull();
  });

  it('질문이 없으면(예전 결과·막힌 계획) 아무것도 그리지 않는다', () => {
    const { container } = render(<PlanQuestions questions={[]} />);

    expect(container).toBeEmptyDOMElement();
  });
});
