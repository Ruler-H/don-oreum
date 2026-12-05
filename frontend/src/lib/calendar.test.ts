import { describe, expect, it } from 'vitest';
import type { CalendarEvent } from '../api/types';
import { calendarDate, googleCalendarUrl, icsOf } from './calendar';

const SAVING: CalendarEvent = {
  action_order: 1,
  title: '적금 넣는 날: 카카오뱅크 AI 목표적금',
  description: '12월 25일 월급날에 자동이체 걸기\n근거: 저축 여력 32만 원, 줄일 돈; 27만 원',
  date: '2026-12-25',
  repeat_months: 12,
};
const REVIEW: CalendarEvent = {
  action_order: null,
  title: '돈오름 지난 한 달 실천 점검',
  description: '- 심야 배달 줄이기',
  date: '2026-12-31',
  repeat_months: null,
};

describe('calendar', () => {
  it('구글 캘린더 일정 추가 링크: 하루 종일·매달 반복·서울 시간', () => {
    const url = new URL(googleCalendarUrl(SAVING));

    expect(url.origin + url.pathname).toBe('https://calendar.google.com/calendar/render');
    expect(url.searchParams.get('action')).toBe('TEMPLATE');
    expect(url.searchParams.get('text')).toBe(SAVING.title);
    expect(url.searchParams.get('dates')).toBe('20261225/20261226');
    expect(url.searchParams.get('recur')).toBe('RRULE:FREQ=MONTHLY;COUNT=12');
    expect(url.searchParams.get('details')).toBe(SAVING.description);
    expect(url.searchParams.get('ctz')).toBe('Asia/Seoul');
    // 연말을 넘기는 하루 종일 일정
    expect(new URL(googleCalendarUrl(REVIEW)).searchParams.get('dates')).toBe('20261231/20270101');
    expect(new URL(googleCalendarUrl(REVIEW)).searchParams.get('recur')).toBeNull();
  });

  it('.ics: 일정마다 VEVENT, 글자 처리, CRLF, 75바이트 접기', () => {
    const ics = icsOf([SAVING, REVIEW], new Date('2026-12-05T01:02:03Z'));
    const lines = ics.split('\r\n');

    expect(lines[0]).toBe('BEGIN:VCALENDAR');
    expect(ics.match(/BEGIN:VEVENT/g)).toHaveLength(2);
    expect(ics).toContain('DTSTART;VALUE=DATE:20261225');
    expect(ics).toContain('DTEND;VALUE=DATE:20261226');
    expect(ics).toContain('RRULE:FREQ=MONTHLY;COUNT=12');
    expect(ics).toContain('DTSTAMP:20261205T010203Z');
    expect(ics.endsWith('END:VCALENDAR\r\n')).toBe(true);
    // 줄바꿈·쉼표·세미콜론은 이스케이프 (접은 줄을 펴서 확인)
    const unfolded = ics.replaceAll('\r\n ', '');
    expect(unfolded).toContain(String.raw`걸기\n근거: 저축 여력 32만 원\, 줄일 돈\; 27만 원`);
    // 어떤 줄도 75바이트를 넘지 않는다 (한글 3바이트)
    const encoder = new TextEncoder();
    expect(lines.every((l) => encoder.encode(l).length <= 75)).toBe(true);
  });

  it('날짜 표시는 백엔드 날짜 그대로', () => {
    expect(calendarDate(SAVING)).toBe('12월 25일부터 매달 12번');
    expect(calendarDate(REVIEW)).toBe('12월 31일');
  });
});
