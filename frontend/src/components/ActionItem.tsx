import { useState } from 'react';
import type { CalendarEvent, PlanAction } from '../api/types';
import { calendarDate, googleCalendarUrl } from '../lib/calendar';
import { formatWon } from '../lib/format';

const LABEL: Record<PlanAction['action_type'], string> = {
  open_product: '적금',
  apply_benefit: '혜택',
  cut_spending: '지출',
  use_local_currency: '탐나는전',
};

// 유형 아이콘 (24×24 선, 색은 유형마다 App.css)
const ICON: Record<PlanAction['action_type'], string> = {
  // 쌓인 동전: 적금
  open_product:
    'M4 17c0 1.7 3.6 3 8 3s8-1.3 8-3 M4 13c0 1.7 3.6 3 8 3s8-1.3 8-3 M4 9c0 1.7 3.6 3 8 3s8-1.3 8-3-3.6-3-8-3-8 1.3-8 3Z M4 9v8 M20 9v8',
  // 리본 달린 선물: 혜택
  apply_benefit: 'M4 11h16v9H4z M3 7h18v4H3z M12 7v13 M12 7c-2-3-6-3-5 0 M12 7c2-3 6-3 5 0',
  // 카드: 탐나는전
  use_local_currency: 'M3 6h18v12H3z M3 10h18 M7 15h4',
  // 가위: 지출 줄이기
  cut_spending: 'M6 7a2.5 2.5 0 1 0 0.01 0 M6 17a2.5 2.5 0 1 0 0.01 0 M8 8.5 20 18 M8 15.5 20 6',
};

// 설명이 이보다 길면 두 줄로 줄이고 펼칠 수 있게 한다
const LONG_DETAIL = 60;

/** 이번 달 할 일 한 줄: 체크박스 · 유형 아이콘 · 제목 · 오른쪽 금액, 아래 설명(두 줄, 펼치기) */
export function ActionItem({
  action: a,
  event,
  onToggle,
}: {
  action: PlanAction;
  /** 이 할 일의 캘린더 일정 (백엔드가 날짜를 정한다) */
  event?: CalendarEvent;
  /** 체크할 때마다 (아래 합계 상자가 몇 개 했는지 보여 준다) */
  onToggle?: (done: boolean) => void;
}) {
  const [done, setDone] = useState(false);
  const [open, setOpen] = useState(false);
  const long = a.detail.length > LONG_DETAIL;
  return (
    <li className="actions__item" data-type={a.action_type} data-done={done}>
      <label className="actions__check">
        <input
          type="checkbox"
          checked={done}
          onChange={(e) => {
            setDone(e.target.checked);
            onToggle?.(e.target.checked);
          }}
        />
        {/* 체크하면 그려지는 표시 (네모 위에 겹친다) */}
        <svg className="actions__tick" viewBox="0 0 20 20" aria-hidden="true">
          <path d="M5 10.5l3.2 3.2L15 6.8" pathLength={1} />
        </svg>
        {/* 화면 읽기 프로그램: '완료 표시, 카카오뱅크 AI 목표적금 가입하기, 체크박스' */}
        <span className="visually-hidden">완료 표시, {a.title}</span>
      </label>
      <svg
        className="actions__icon"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden="true"
      >
        <path d={ICON[a.action_type]} />
      </svg>
      <div className="actions__body">
        <p className="actions__head">
          <span className="actions__title">
            <span className="actions__type">{LABEL[a.action_type]}</span> {a.title}
          </span>
          {a.monthly_impact > 0 && (
            <span className="actions__amount num">
              {a.conditional && <small>자격 충족 시</small>}월 {formatWon(a.monthly_impact)}
            </span>
          )}
        </p>
        <p className="actions__detail" data-clamped={long && !open}>
          {a.detail}
        </p>
        {long && (
          <button type="button" className="actions__more" onClick={() => setOpen((v) => !v)}>
            {open ? '접기' : '더 보기'}
          </button>
        )}
        {/* 금액이 어디서 나왔는지 (백엔드가 앞 단계 결과로 만든 문장 그대로) */}
        {a.basis && (
          <p className="actions__basis num">
            <span className="actions__basis-label">근거</span> {a.basis}
          </p>
        )}
        {event && (
          <a
            className="actions__calendar"
            href={googleCalendarUrl(event)}
            target="_blank"
            rel="noreferrer"
          >
            구글 캘린더에 추가 <span className="muted num">({calendarDate(event)})</span>
          </a>
        )}
      </div>
    </li>
  );
}
