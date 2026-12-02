import type { CSSProperties } from 'react';
import type { Agent, ProgressEvent, UserPlan } from '../api/types';
import { agentProgress, isFinished, type AgentStatus } from '../lib/agents';
import { formatRate } from '../lib/format';
import { STEP_LABELS } from '../lib/steps';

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
    agents: ['data', 'spending'],
    detail: (plan) => `새는 돈 ${Math.min(plan.spending.leaks.length, 3)}곳`,
  },
  {
    id: 'benefits',
    label: STEP_LABELS[1],
    agents: ['benefits'],
    detail: (plan) => {
      const possible = plan.benefits.benefits.filter((b) => b.eligibility !== 'ineligible');
      return `혜택 ${possible.length}개`;
    },
  },
  {
    id: 'savings',
    label: STEP_LABELS[2],
    agents: ['products'],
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
    agents: ['planner', 'guardrail'],
    detail: (plan) => `할 일 ${plan.plan.actions.length}개`,
  },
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
  const progress = events ? agentProgress(events) : null;

  function statusOf(step: Step): AgentStatus {
    if (plan) return 'done';
    if (!progress) return 'waiting';
    const statuses = step.agents.map((a) => progress[a].status);
    if (statuses.includes('error')) return 'error';
    if (statuses.every(isFinished)) return 'done';
    if (statuses.some((s) => s !== 'waiting')) return 'running';
    return 'waiting';
  }

  return (
    <nav className="steps" aria-label="오름 단계">
      <ol className="steps__list">
        {STEPS.map((step, i) => {
          const status = statusOf(step);
          return (
            <li
              key={step.id}
              className="steps__item"
              data-status={status}
              style={{ '--step': i } as CSSProperties}
            >
              <span className="steps__index num">{i + 1}</span>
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
