import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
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
});
