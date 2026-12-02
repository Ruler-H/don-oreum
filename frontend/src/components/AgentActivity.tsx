import type { Agent, ProgressEvent, StepTiming, ToolEvent } from '../api/types';
import { AGENTS, agentProgress, parallelGain, toolCalls, type AgentStatus } from '../lib/agents';

const STATUS_TEXT: Record<AgentStatus, string> = {
  waiting: '기다리는 중',
  running: '일하는 중',
  done: '끝',
  fallback: '기본 결과로 대신',
  error: '실패',
};

type Props = { events: ProgressEvent[]; tools?: ToolEvent[]; only?: Agent[] };

/**
 * 로딩 중: 에이전트마다 지금 무엇을 하는지. 여러 개가 동시에 "일하는 중"이면 병렬이다.
 * 에이전트가 MCP 클라이언트로 부르는 도구를 그 아래에 보여 준다.
 */
export function AgentActivity({ events, tools = [], only }: Props) {
  const progress = agentProgress(events);
  const calls = toolCalls(tools);
  return (
    <ol className="agents" aria-label="에이전트 진행 상황">
      {AGENTS.filter((a) => !only || only.includes(a.id)).map((agent) => {
        const { status, seconds } = progress[agent.id];
        return (
          <li key={agent.id} className="agents__item" data-status={status}>
            <span className="agents__mark" aria-hidden="true">
              {status === 'done' ? '✓' : status === 'fallback' ? '–' : ''}
            </span>
            <span className="agents__name">{agent.label}</span>
            <span className="agents__detail">{agent.detail}</span>
            <span className="agents__status num">
              {status === 'done' && seconds !== null
                ? `${seconds.toFixed(1)}초`
                : STATUS_TEXT[status]}
            </span>
            {calls[agent.id] && (
              <ul className="agents__tools" aria-label={`${agent.label}가 부른 MCP 도구`}>
                {calls[agent.id]!.map((call, i) => (
                  <li key={i} className="agents__tool" data-status={call.status}>
                    {call.tool}
                  </li>
                ))}
              </ul>
            )}
          </li>
        );
      })}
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
  return (
    <p className="agents-summary">
      에이전트 <strong className="num">{agents}개</strong>
      {toolCount > 0 && (
        <>
          가 MCP 도구를 <strong className="num">{toolCount}번</strong> 불러
        </>
      )}
      {toolCount > 0 ? ' ' : '가 '}
      <strong className="num">{total.toFixed(1)}초</strong> 만에 계획을 만들었어요.
      {showGain && (
        <>
          {' '}
          지출·혜택·적금을 동시에 분석해, 하나씩 차례로 했다면 걸렸을 약{' '}
          <span className="num">{sequential.toFixed(1)}초</span>보다 빨랐어요.
        </>
      )}
    </p>
  );
}
