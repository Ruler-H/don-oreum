import type { CSSProperties } from 'react';
import { useScrollSpy } from '../hooks/useScrollSpy';
import type { Agent, ProgressEvent, UserPlan } from '../api/types';
import { agentProgress } from '../lib/agents';
import { formatRate } from '../lib/format';
import { ICONS, LOADING_TEXT, STEP_AGENTS, STEP_LABELS, stepStatuses } from '../lib/steps';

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
    detail: (plan) =>
      plan.spending.leaks.length === 0
        ? '지출 확인'
        : plan.spending.transactions_known
          ? `새는 돈 ${Math.min(plan.spending.leaks.length, 3)}곳`
          : `줄일 곳 ${Math.min(plan.spending.leaks.length, 3)}곳`,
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

type Props = { plan: UserPlan | null; events: ProgressEvent[] | null };

const SECTION_IDS = STEPS.map((s) => s.id);

/**
 * 오름 단계. 결과가 나오면 단계 이름은 각 구획으로 가는 알약 모양 탭이 되고,
 * 스크롤해서 보고 있는 구획의 탭을 강조하며 깃발이 그 단계로 옮겨 간다 (스크롤 스파이).
 */
export function OreumSteps({ plan, events }: Props) {
  const statuses = stepStatuses(events ? agentProgress(events) : null, Boolean(plan));
  const active = useScrollSpy(SECTION_IDS, Boolean(plan));
  const activeIndex = active ? SECTION_IDS.indexOf(active) : -1;

  return (
    <nav className="steps" aria-label="오름 단계">
      <ol
        className="steps__list"
        style={activeIndex >= 0 ? ({ '--active': activeIndex } as CSSProperties) : undefined}
      >
        {activeIndex >= 0 && (
          // 보고 있는 단계 위에 꽂힌 깃발 (단계를 옮기면 따라 움직인다)
          <li className="steps__flag" aria-hidden="true">
            <svg viewBox="0 0 16 20">
              <line x1="2" y1="1" x2="2" y2="19" />
              <path d="M2 1.5 L14 5 L2 8.5 Z" />
            </svg>
          </li>
        )}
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
                <a
                  href={`#${step.id}`}
                  className="steps__label steps__tab"
                  aria-current={active === step.id ? 'location' : undefined}
                >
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
