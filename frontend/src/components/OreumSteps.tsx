import type { CSSProperties } from 'react';
import type { Agent, ProgressEvent, UserPlan } from '../api/types';
import { agentProgress, type AgentStatus } from '../lib/agents';
import { formatRate } from '../lib/format';
import { STEP_AGENTS, STEP_LABELS, stepStatuses } from '../lib/steps';

type Step = {
  id: string;
  label: string;
  agents: Agent[];
  detail: (plan: UserPlan) => string;
};

// 오름을 오르듯: 지출 점검 → 혜택 찾기 → 적금 시작 → 이번 달 계획.
// 각 칸은 그 칸을 맡은 에이전트가 모두 끝나면 오른다.
// 설명은 모바일 한 칸(약 80px)에 한 줄로 들어가게 짧게 쓴다 (자세한 내용은 아래 각 구획에).
const STEPS: Step[] = [
  {
    id: 'spending',
    label: STEP_LABELS[0],
    agents: STEP_AGENTS[0],
    detail: (plan) => `새는 돈 ${Math.min(plan.spending.leaks.length, 3)}곳`,
  },
  {
    id: 'benefits',
    label: STEP_LABELS[1],
    agents: STEP_AGENTS[1],
    detail: (plan) => {
      const possible = plan.benefits.benefits.filter((b) => b.eligibility !== 'ineligible');
      return `혜택 ${possible.length}개`;
    },
  },
  {
    id: 'savings',
    label: STEP_LABELS[2],
    agents: STEP_AGENTS[2],
    detail: (plan) => {
      const pick = plan.products.candidates.find(
        (c) => c.product_code === plan.products.recommended_product_code,
      );
      return pick ? formatRate(pick.expected_rate) : '적금 없음';
    },
  },
  {
    id: 'plan',
    label: STEP_LABELS[3],
    agents: STEP_AGENTS[3],
    detail: (plan) => `할 일 ${plan.plan.actions.length}개`,
  },
];

// 단계 아이콘 (24×24 선): 지출 점검 돋보기 / 혜택 선물 / 적금 동전 / 계획 체크 목록
const ICONS = [
  'M10.5 4a6.5 6.5 0 1 0 0.01 0 M15.5 15.5 20 20',
  'M4 11h16v9H4z M3 7h18v4H3z M12 7v13 M12 7c-2-3-6-3-5 0 M12 7c2-3 6-3 5 0',
  'M4 17c0 1.7 3.6 3 8 3s8-1.3 8-3 M4 13c0 1.7 3.6 3 8 3s8-1.3 8-3 M4 9c0 1.7 3.6 3 8 3s8-1.3 8-3-3.6-3-8-3-8 1.3-8 3Z M4 9v8 M20 9v8',
  'M9 6h11 M9 12h11 M9 18h11 M4 6l1 1 2-2 M4 12l1 1 2-2 M4 18l1 1 2-2',
];

const LOADING_TEXT: Record<AgentStatus, string> = {
  waiting: '',
  running: '살펴보는 중',
  done: '다 봤어요',
  fallback: '다 봤어요',
  error: '문제가 생겼어요',
};

type Props = { plan: UserPlan | null; events: ProgressEvent[] | null };

export function OreumSteps({ plan, events }: Props) {
  const statuses = stepStatuses(events ? agentProgress(events) : null, Boolean(plan));

  return (
    <nav className="steps" aria-label="오름 단계">
      <ol className="steps__list">
        {STEPS.map((step, i) => {
          const status = statuses[i];
          return (
            <li
              key={step.id}
              className="steps__item"
              data-status={status}
              style={{ '--step': i } as CSSProperties}
            >
              <span className="steps__mark">
                <span className="steps__index num">{i + 1}</span>
                <svg
                  className="steps__icon"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.8"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  aria-hidden="true"
                >
                  <path d={ICONS[i]} />
                </svg>
              </span>
              {plan ? (
                <a href={`#${step.id}`} className="steps__label">
                  {step.label}
                </a>
              ) : (
                <span className="steps__label">{step.label}</span>
              )}
              <span className="steps__detail">
                {plan ? step.detail(plan) : LOADING_TEXT[status]}
              </span>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
