import type { CalendarEvent } from '../api/types';

// 일정 날짜·문구는 백엔드(plan.calendar)가 정한다. 여기서는 형식만 바꾼다 (하루 종일 일정).

/** '2026-12-10' → '20261210' */
function compact(day: string): string {
  return day.replaceAll('-', '');
}

/** 하루 종일 일정의 끝 날짜 (다음 날, 캘린더 형식이 끝 날짜를 포함하지 않는다) */
function nextDay(day: string): string {
  const [y, m, d] = day.split('-').map(Number);
  const next = new Date(Date.UTC(y, m - 1, d + 1));
  return next.toISOString().slice(0, 10).replaceAll('-', '');
}

/** '12월 25일부터 매달 12번' / '12월 6일' (날짜는 백엔드 값) */
export function calendarDate(event: CalendarEvent): string {
  const [, m, d] = event.date.split('-').map(Number);
  return `${m}월 ${d}일${event.repeat_months ? `부터 매달 ${event.repeat_months}번` : ''}`;
}

function rrule(event: CalendarEvent): string | null {
  return event.repeat_months ? `RRULE:FREQ=MONTHLY;COUNT=${event.repeat_months}` : null;
}

/** 구글 캘린더 '일정 추가' 화면 링크 (로그인한 계정에서 저장만 누르면 된다. 연동·권한 없음) */
export function googleCalendarUrl(event: CalendarEvent): string {
  const params = new URLSearchParams({
    action: 'TEMPLATE',
    text: event.title,
    dates: `${compact(event.date)}/${nextDay(event.date)}`,
    details: event.description,
    ctz: 'Asia/Seoul',
  });
  const recur = rrule(event);
  if (recur) params.set('recur', recur);
  return `https://calendar.google.com/calendar/render?${params.toString()}`;
}

/** iCalendar(RFC 5545) 글자 처리: 역슬래시·쉼표·세미콜론·줄바꿈 */
function escapeText(text: string): string {
  return text
    .replaceAll('\\', '\\\\')
    .replaceAll(';', '\\;')
    .replaceAll(',', '\\,')
    .replaceAll(/\r?\n/g, '\\n');
}

/** 한 줄이 75바이트(UTF-8)를 넘으면 접는다 (다음 줄은 공백 하나로 시작). 한글이 쪼개지지 않게 글자 단위로 */
function fold(line: string): string {
  const encoder = new TextEncoder();
  const parts: string[] = [];
  let current = '';
  let size = 0;
  for (const char of line) {
    const bytes = encoder.encode(char).length;
    const limit = parts.length === 0 ? 75 : 74; // 이어지는 줄은 앞의 공백 1바이트
    if (size + bytes > limit) {
      parts.push(current);
      current = '';
      size = 0;
    }
    current += char;
    size += bytes;
  }
  parts.push(current);
  return parts.join('\r\n ');
}

function stamp(now: Date): string {
  return now
    .toISOString()
    .replaceAll(/[-:]/g, '')
    .replace(/\.\d{3}/, '');
}

/** 여러 일정을 .ics 파일 내용으로 (애플·아웃룩 캘린더 등에서 열면 한 번에 추가) */
export function icsOf(events: CalendarEvent[], now = new Date()): string {
  const lines = [
    'BEGIN:VCALENDAR',
    'VERSION:2.0',
    'PRODID:-//don-oreum//plan//KO',
    'CALSCALE:GREGORIAN',
    'METHOD:PUBLISH',
  ];
  events.forEach((event, i) => {
    const recur = rrule(event);
    lines.push(
      'BEGIN:VEVENT',
      `UID:${compact(event.date)}-${event.action_order ?? 'review'}-${i}@don-oreum`,
      `DTSTAMP:${stamp(now)}`,
      `DTSTART;VALUE=DATE:${compact(event.date)}`,
      `DTEND;VALUE=DATE:${nextDay(event.date)}`,
      ...(recur ? [recur] : []),
      `SUMMARY:${escapeText(event.title)}`,
      `DESCRIPTION:${escapeText(event.description)}`,
      'END:VEVENT',
    );
  });
  lines.push('END:VCALENDAR');
  return lines.map(fold).join('\r\n') + '\r\n';
}

/** .ics 파일 내려받기 */
export function downloadIcs(events: CalendarEvent[], filename: string): void {
  const blob = new Blob([icsOf(events)], { type: 'text/calendar;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}
