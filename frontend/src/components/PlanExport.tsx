import type { CalendarEvent } from '../api/types';
import { calendarDate, downloadIcs, googleCalendarUrl } from '../lib/calendar';

type Props = { events: CalendarEvent[] };

/**
 * 계획을 실제 행동으로: 할 일을 캘린더에 넣고(구글 캘린더 추가 링크·.ics) 계획을 PDF로 저장(인쇄).
 * 일정 날짜·문구는 백엔드(plan.calendar)가 정한다. 연동 로그인·권한은 쓰지 않는다.
 */
export function PlanExport({ events }: Props) {
  // 할 일에 붙지 않은 일정 (한 달 뒤 실천 점검)은 여기서 링크를 준다
  const extra = events.filter((e) => e.action_order == null);
  return (
    <div className="export">
      <h3 className="subsection-title">계획을 행동으로</h3>
      {events.length > 0 && (
        <>
          <p className="export__lead">
            할 일마다 &lsquo;구글 캘린더에 추가&rsquo;를 누르면 날짜가 채워진 일정이 열려요. 저장만
            누르면 돼요. 노션 캘린더는 연결한 구글 캘린더 일정을 함께 보여 줘요.
          </p>
          {extra.map((e) => (
            <p key={e.title}>
              <a
                className="actions__calendar"
                href={googleCalendarUrl(e)}
                target="_blank"
                rel="noreferrer"
              >
                {e.title} 구글 캘린더에 추가 <span className="muted num">({calendarDate(e)})</span>
              </a>
            </p>
          ))}
        </>
      )}
      <div className="export__buttons">
        {events.length > 0 && (
          <button
            type="button"
            className="button button--secondary"
            onClick={() => downloadIcs(events, 'don-oreum-plan.ics')}
          >
            일정 {events.length}개 한 번에 받기 (.ics)
          </button>
        )}
        <button type="button" className="button button--secondary" onClick={() => window.print()}>
          계획 PDF로 저장
        </button>
      </div>
      <p className="muted export__note">
        .ics 파일은 애플·아웃룩 캘린더에서 열면 한 번에 추가돼요. PDF는 인쇄 창에서 &lsquo;PDF로
        저장&rsquo;을 고르세요.
      </p>
    </div>
  );
}
