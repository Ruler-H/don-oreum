import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import type { PlanAction } from '../api/types';
import { ActionItem } from './ActionItem';

const ACTION = {
  action_type: 'open_product',
  title: '카카오뱅크 AI 목표적금 가입하기',
  detail: '월급이 들어오면 먼저 적금으로 빠지게 하세요.',
  monthly_impact: 500_000,
  ref_id: 'KAKAO',
} as PlanAction;

describe('ActionItem', () => {
  it("체크박스는 '완료 표시, 할 일 제목'으로 읽힌다 (예전: '…가입하기 했어요')", async () => {
    render(
      <ul>
        <ActionItem action={ACTION} />
      </ul>,
    );

    const box = screen.getByRole('checkbox', {
      name: '완료 표시, 카카오뱅크 AI 목표적금 가입하기',
    });
    expect(box).not.toBeChecked();
    await userEvent.click(box);
    expect(box).toBeChecked();
  });

  it('체크하고 풀 때마다 알린다 (아래 합계 상자가 몇 개 했는지 센다)', async () => {
    const onToggle = vi.fn();
    render(
      <ul>
        <ActionItem action={ACTION} onToggle={onToggle} />
      </ul>,
    );

    const box = screen.getByRole('checkbox');
    await userEvent.click(box);
    await userEvent.click(box);
    expect(onToggle.mock.calls).toEqual([[true], [false]]);
  });

  it('금액의 근거를 백엔드 문장 그대로 붙인다', () => {
    const basis = '심야 배달 월평균 33만 5,000원(월 14회) 중 16만 7,000원, 약 50%';
    render(
      <ul>
        <ActionItem action={{ ...ACTION, basis }} />
      </ul>,
    );

    expect(screen.getByText(basis, { exact: false }).closest('p')).toHaveTextContent(
      `근거 ${basis}`,
    );
  });

  it('근거가 없는 할 일(지출 기록하기 등)은 근거 줄을 그리지 않는다', () => {
    render(
      <ul>
        <ActionItem action={{ ...ACTION, basis: '' }} />
      </ul>,
    );

    expect(screen.queryByText('근거')).not.toBeInTheDocument();
  });

  it('일정이 있으면 날짜가 채워진 구글 캘린더 추가 링크를 붙인다', () => {
    render(
      <ul>
        <ActionItem
          action={ACTION}
          event={{
            action_order: 1,
            title: '적금 넣는 날',
            description: '자동이체',
            date: '2026-12-25',
            repeat_months: 12,
          }}
        />
      </ul>,
    );

    const link = screen.getByRole('link', { name: /구글 캘린더에 추가/ });
    expect(link).toHaveTextContent('12월 25일부터 매달 12번');
    expect(link.getAttribute('href')).toContain('dates=20261225%2F20261226');
  });
});
