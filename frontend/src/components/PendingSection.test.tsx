import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { PendingSection } from './PendingSection';

describe('PendingSection', () => {
  it('결과 구획과 같은 제목에 상태를 글자로 보여 주고, 진행 중임을 알린다', () => {
    render(<PendingSection title="1. 지출 점검" detail="여기에 나와요." status="running" />);

    const section = screen.getByRole('heading', { name: '1. 지출 점검' }).closest('section')!;
    expect(section).toHaveAttribute('aria-busy', 'true');
    expect(section).toHaveTextContent('분석 중');
    expect(section).toHaveTextContent('여기에 나와요.');
  });

  it('기다리는 이유가 있으면 기다리는 동안 그 이유를 보여 준다', () => {
    const { rerender } = render(
      <PendingSection
        title="4. 이번 달 계획"
        detail="할 일"
        status="waiting"
        waitingNote="앞 단계 뒤"
      />,
    );
    expect(screen.getByText('앞 단계 뒤')).toBeInTheDocument();

    rerender(
      <PendingSection
        title="4. 이번 달 계획"
        detail="할 일"
        status="running"
        waitingNote="앞 단계 뒤"
      />,
    );
    expect(screen.getByText('할 일')).toBeInTheDocument();
  });
});
