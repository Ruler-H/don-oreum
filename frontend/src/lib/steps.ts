import type { Agent } from '../api/types';
import { isFinished, type AgentProgress, type AgentStatus } from './agents';

// 오름을 오르는 네 단계 (첫 화면 일러스트·진행 화면·결과의 오름 단계가 같은 이름을 쓴다)
export const STEP_LABELS = ['지출 점검', '혜택 찾기', '적금 시작', '이번 달 계획'] as const;

// 단계마다 맡은 에이전트. 맡은 에이전트가 모두 끝나면 그 단계를 오른다
export const STEP_AGENTS: Agent[][] = [
  ['data', 'spending'],
  ['benefits'],
  ['products'],
  ['planner', 'guardrail'],
];

/** 단계별 상태. 결과가 나왔으면 모두 done, 진행 상황이 없으면 모두 waiting */
export function stepStatuses(progress: AgentProgress | null, finished = false): AgentStatus[] {
  return STEP_AGENTS.map((agents) => {
    if (finished) return 'done';
    if (!progress) return 'waiting';
    const statuses = agents.map((a) => progress[a].status);
    if (statuses.includes('error')) return 'error';
    if (statuses.every(isFinished)) return 'done';
    if (statuses.some((s) => s !== 'waiting')) return 'running';
    return 'waiting';
  });
}
