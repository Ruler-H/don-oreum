import type { Agent } from '../api/types';
import { isFinished, type AgentProgress, type AgentStatus } from './agents';

// 오름을 오르는 네 단계 (첫 화면 일러스트·진행 화면·결과의 오름 단계가 같은 이름을 쓴다)
export const STEP_LABELS = ['지출 점검', '혜택 찾기', '적금 시작', '이번 달 계획'] as const;

// 진행 중 결과 자리 카드에 쓰는 '여기에 무엇이 나오는지'
export const STEP_DETAILS = [
  '카테고리별 지출과 저축 여력, 줄일 수 있는 돈이 여기에 나와요.',
  '받을 수 있는 청년 정책과 자격 판정이 여기에 나와요.',
  '맞는 적금과 매달 넣을 돈, 만기 금액이 여기에 나와요.',
  '이번 달 할 일과 자동 점검 결과가 여기에 나와요.',
] as const;
export const PLAN_WAITING = '지출 점검·혜택 찾기·적금 시작이 끝나면 계획을 세워요.';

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

// 단계 아이콘 (24×24 선): 지출 점검 돋보기 / 혜택 선물 / 적금 동전 / 계획 체크 목록
export const ICONS = [
  'M10.5 4a6.5 6.5 0 1 0 0.01 0 M15.5 15.5 20 20',
  'M4 11h16v9H4z M3 7h18v4H3z M12 7v13 M12 7c-2-3-6-3-5 0 M12 7c2-3 6-3 5 0',
  'M4 17c0 1.7 3.6 3 8 3s8-1.3 8-3 M4 13c0 1.7 3.6 3 8 3s8-1.3 8-3 M4 9c0 1.7 3.6 3 8 3s8-1.3 8-3-3.6-3-8-3-8 1.3-8 3Z M4 9v8 M20 9v8',
  'M9 6h11 M9 12h11 M9 18h11 M4 6l1 1 2-2 M4 12l1 1 2-2 M4 18l1 1 2-2',
];

export const LOADING_TEXT: Record<AgentStatus, string> = {
  waiting: '',
  running: '살펴보는 중',
  done: '다 봤어요',
  fallback: '다 봤어요',
  error: '문제가 생겼어요',
};
