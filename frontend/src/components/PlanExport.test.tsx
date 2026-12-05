import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { CalendarEvent } from '../api/types';
import * as calendar from '../lib/calendar';
import { PlanExport } from './PlanExport';

const EVENTS: CalendarEvent[] = [
  {
    action_order: 1,
    title: '적금 넣는 날',
    description: '자동이체',
    date: '2026-12-25',
    repeat_months: 12,
  },
  {
    action_order: null,
    title: '돈오름 지난 한 달 실천 점검',
    description: '- 배달',
    date: '2027-01-04',
    repeat_months: null,
  },
];

describe('PlanExport', () => {
  afterEach(() => vi.restoreAllMocks());

  it('할 일에 붙지 않은 일정은 여기서 구글 캘린더 링크를 주고, .ics 로 한 번에 받는다', async () => {
    const download = vi.spyOn(calendar, 'downloadIcs').mockImplementation(() => {});
    render(<PlanExport events={EVENTS} />);

    const link = screen.getByRole('link', {
      name: /돈오름 지난 한 달 실천 점검 구글 캘린더에 추가/,
    });
    expect(link).toHaveAttribute('href', expect.stringContaining('calendar.google.com'));
    expect(link).toHaveAttribute('target', '_blank');

    await userEvent.click(screen.getByRole('button', { name: '일정 2개 한 번에 받기 (.ics)' }));
    expect(download).toHaveBeenCalledWith(EVENTS, 'don-oreum-plan.ics');
  });

  it('PDF 저장은 브라우저 인쇄 창을 연다', async () => {
    const print = vi.spyOn(window, 'print').mockImplementation(() => {});
    render(<PlanExport events={[]} />);

    expect(screen.queryByRole('button', { name: /\.ics/ })).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: '계획 PDF로 저장' }));
    expect(print).toHaveBeenCalled();
  });
});
