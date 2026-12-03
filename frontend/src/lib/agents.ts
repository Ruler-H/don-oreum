import type { Agent, ProgressEvent, StepTiming, ToolEvent } from '../api/types';

// 화면에 보여 주는 에이전트 순서와 이름 (backend STEP_AGENT 의 키)
export const AGENTS: { id: Agent; label: string; detail: string }[] = [
  { id: 'data', label: '데이터 조회', detail: '프로필·거래 내역·목표' },
  { id: 'spending', label: '지출 분석', detail: '새는 돈 찾기' },
  { id: 'benefits', label: '혜택 탐색', detail: '청년 정책 검색' },
  { id: 'products', label: '상품 비교', detail: '적금 금리·우대 조건' },
  { id: 'planner', label: '플래너', detail: '이번 달 할 일' },
  { id: 'guardrail', label: '가드레일', detail: '표현·숫자 점검' },
];

/**
 * 직접 입력 모드의 에이전트 설명. 사람(합성 데이터)처럼 프로필·거래 내역을 조회하지 않는다.
 * 항목별 지출은 거래가 없어 새는 돈이 아니라 목표를 위해 줄여 볼 지출을 찾는다.
 */
export function quickAgentDetails(hasTransactions: boolean): Partial<Record<Agent, string>> {
  return hasTransactions
    ? { data: '입력한 조건·거래 내역 정리', spending: '새는 돈 찾기' }
    : { data: '입력한 조건·지출 정리', spending: '줄일 지출 찾기' };
}

export type AgentStatus = 'waiting' | 'running' | 'done' | 'fallback' | 'error';
export type AgentProgress = Record<Agent, { status: AgentStatus; seconds: number | null }>;

/** 이벤트 목록 → 에이전트별 현재 상태 (같은 에이전트가 다시 시작하면 다시 running) */
export function agentProgress(events: ProgressEvent[]): AgentProgress {
  const progress = Object.fromEntries(
    AGENTS.map((a) => [a.id, { status: 'waiting', seconds: null }]),
  ) as AgentProgress;
  for (const e of events) {
    progress[e.agent] =
      e.status === 'start'
        ? { status: 'running', seconds: null }
        : { status: e.status, seconds: e.seconds };
  }
  return progress;
}

export type ToolCall = { tool: string; status: ToolEvent['status'] };

/** 도구 알림 → 에이전트별 MCP 도구 호출 목록 (부른 순서, 끝나면 상태가 바뀐다) */
export function toolCalls(events: ToolEvent[]): Partial<Record<Agent, ToolCall[]>> {
  const calls: Partial<Record<Agent, ToolCall[]>> = {};
  for (const e of events) {
    const list = (calls[e.agent] ??= []);
    if (e.status === 'start') {
      list.push({ tool: e.tool, status: 'start' });
    } else {
      const open = list.find((c) => c.tool === e.tool && c.status === 'start');
      if (open) open.status = e.status;
    }
  }
  return calls;
}

/** 끝난 상태 (대체 결과도 끝난 것으로 본다) */
export function isFinished(status: AgentStatus): boolean {
  return status === 'done' || status === 'fallback';
}

// MCP 도구의 함수 이름 대신 보여 줄 역할 이름 (backend agents/mcp_server.py 의 도구)
const TOOL_LABELS: Record<string, string> = {
  get_user_profile: '프로필 확인',
  get_savings_goal: '저축 목표 확인',
  get_monthly_spending: '월별 지출 집계',
  find_leaks: '새는 돈 찾기',
  estimate_local_currency: '탐나는전 적립 계산',
  search_savings: '적금 상품 검색',
  get_saving_conditions: '우대 조건 확인',
  search_policies: '청년 정책 검색',
  get_policies: '핵심 정책 확인',
  calculate_savings: '만기 금액 계산',
};

/** 도구 함수 이름 → 사용자에게 보여 줄 역할 이름 (모르는 도구는 함수 이름을 드러내지 않는다) */
export function toolLabel(tool: string): string {
  return TOOL_LABELS[tool] ?? '자료 조회';
}

export function agentLabel(id: Agent): string {
  return AGENTS.find((a) => a.id === id)?.label ?? id;
}

/** 결과의 단계 기록 → 실제 걸린 시간과, 하나씩 차례로 했다면 걸렸을 시간(단계 시간의 합) */
export function parallelGain(steps: StepTiming[], totalSeconds: number) {
  const sequential = steps.reduce((sum, s) => sum + s.seconds, 0);
  return { total: totalSeconds, sequential, agents: new Set(steps.map((s) => s.agent)).size };
}

// 동시에 도는 분석 단계와 화면 이름 (실제로 실행된 것만 문장에 쓴다)
const PARALLEL_LABELS: [Agent, string][] = [
  ['spending', '지출'],
  ['benefits', '혜택'],
  ['products', '적금'],
];

/** 실행된 분석 단계 이름 (예: 직접 입력에서 지출 정보가 없으면 ['혜택', '적금']) */
export function parallelParts(steps: StepTiming[]): string[] {
  const ran = new Set(steps.map((s) => s.agent));
  return PARALLEL_LABELS.filter(([agent]) => ran.has(agent)).map(([, label]) => label);
}

/** 무엇을 만들었는지: 플래너가 돌았으면 계획, 아니면 혜택·적금 추천 */
export function madeWhat(steps: StepTiming[]): string {
  return steps.some((s) => s.agent === 'planner') ? '계획' : '혜택·적금 추천';
}
