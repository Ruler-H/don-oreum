import type { CSSProperties } from 'react';
import type { Agent, ProgressEvent, StepTiming, ToolEvent } from '../api/types';
import {
  AGENTS,
  agentProgress,
  madeWhat,
  parallelGain,
  parallelParts,
  toolCalls,
  toolLabel,
  type AgentStatus,
} from '../lib/agents';
import { withJosa } from '../lib/josa';

const STATUS_TEXT: Record<AgentStatus, string> = {
  waiting: '기다리는 중',
  running: '일하는 중',
  done: '끝',
  fallback: '기본 결과로 대신',
  error: '실패',
};

// 상태 아이콘 안의 글자 (작업 중은 CSS 로 도는 고리, 대기는 빈 원)
const STATUS_MARK: Record<AgentStatus, string> = {
  waiting: '',
  running: '',
  done: '✓',
  fallback: '–',
  error: '!',
};

// 실행 순서: 데이터 조회 → (지출 분석 ∥ 혜택 탐색 ∥ 상품 비교) → 플래너 → 가드레일
const STAGES: Agent[][] = [
  ['data'],
  ['spending', 'benefits', 'products'],
  ['planner'],
  ['guardrail'],
];

type Props = {
  events: ProgressEvent[];
  tools?: ToolEvent[];
  only?: Agent[];
  /** 에이전트 설명 바꾸기 (직접 입력 모드: quickAgentDetails) */
  details?: Partial<Record<Agent, string>>;
};

/**
 * 로딩 중: 에이전트마다 지금 무엇을 하는지. 동시에 도는 에이전트는 한 줄에 나란히 놓는다.
 * 에이전트가 MCP 클라이언트로 부르는 도구는 기본으로 접어 두고, 펼치면 코드 배지로 보여 준다.
 */
export function AgentActivity({ events, tools = [], only, details = {} }: Props) {
  const progress = agentProgress(events);
  const calls = toolCalls(tools);
  const label = (id: Agent) => AGENTS.find((a) => a.id === id)!;
  const stages = STAGES.map((stage) => stage.filter((a) => !only || only.includes(a))).filter(
    (stage) => stage.length > 0,
  );
  return (
    <ol className="agents" aria-label="에이전트 진행 상황">
      {stages.map((stage) => (
        <li
          key={stage.join('-')}
          className="agents__stage"
          data-parallel={stage.length > 1 || undefined}
        >
          {stage.length > 1 && (
            <p className="agents__together">동시에 일하는 에이전트 {stage.length}개</p>
          )}
          <ul className="agents__row" style={{ '--columns': stage.length } as CSSProperties}>
            {stage.map((id) => {
              const agent = label(id);
              const { status, seconds } = progress[id];
              const agentCalls = calls[id];
              return (
                <li key={id} className="agents__item" data-status={status}>
                  <span className="agents__icon" aria-hidden="true">
                    {STATUS_MARK[status]}
                  </span>
                  <span className="agents__name">{agent.label}</span>
                  <span className="agents__status num">
                    {status === 'done' && seconds !== null
                      ? `${seconds.toFixed(1)}초`
                      : STATUS_TEXT[status]}
                  </span>
                  <span className="agents__detail">{details[id] ?? agent.detail}</span>
                  {agentCalls && (
                    <details className="agents__more">
                      <summary>
                        도구 <span className="num">{agentCalls.length}</span>개
                      </summary>
                      <ul
                        className="agents__tools"
                        aria-label={`${withJosa(agent.label, '가')} 부른 MCP 도구`}
                      >
                        {agentCalls.map((call, i) => (
                          <li key={i} className="agents__tool" data-status={call.status}>
                            {toolLabel(call.tool)}
                          </li>
                        ))}
                      </ul>
                    </details>
                  )}
                </li>
              );
            })}
          </ul>
        </li>
      ))}
    </ol>
  );
}

// 동시에 일해서 줄인 시간이 이만큼 넘을 때만 '하나씩 했다면'과 비교한다 (차이가 작으면 오히려 약점)
const MIN_SAVED_SECONDS = 3;
const MIN_SAVED_RATIO = 0.15;

/** 결과 화면: 에이전트·MCP 도구 호출 수와 걸린 시간 (동시 실행 효과가 클 때만 비교) */
export function AgentSummary({
  steps,
  totalSeconds,
  toolCount = 0,
}: {
  steps: StepTiming[];
  totalSeconds: number;
  toolCount?: number;
}) {
  const { total, sequential, agents } = parallelGain(steps, totalSeconds);
  if (steps.length === 0) return null;
  const saved = sequential - total;
  const showGain = saved >= MIN_SAVED_SECONDS && saved / sequential >= MIN_SAVED_RATIO;
  const parts = parallelParts(steps);
  return (
    <p className="agents-summary">
      에이전트 <strong className="num">{agents}개</strong>
      {toolCount > 0 && (
        <>
          가 MCP 도구 <strong className="num">{toolCount}개</strong>를 불러
        </>
      )}
      {toolCount > 0 ? ' ' : '가 '}
      <strong className="num">{total.toFixed(1)}초</strong> 만에 {withJosa(madeWhat(steps), '을')}{' '}
      만들었어요.
      {showGain && (
        <>
          {' '}
          {/* 실제로 함께 돈 분석 단계만 쓴다 (지출 정보가 없는 직접 입력은 혜택·적금 둘) */}
          {parts.length >= 2
            ? `${withJosa(parts.join('·'), '을')} 동시에 분석해`
            : '에이전트가 동시에 일해'}
          , 하나씩 차례로 했다면 걸렸을 약 <span className="num">{sequential.toFixed(1)}초</span>
          보다 빨랐어요.
        </>
      )}
    </p>
  );
}
