import { describe, expect, it } from 'vitest';
import type { ProgressEvent } from '../api/types';
import { agentProgress, parallelGain, toolCalls } from './agents';

const ev = (
  status: ProgressEvent['status'],
  agent: ProgressEvent['agent'],
  seconds: number | null = null,
) => ({ status, agent, step: agent, at: 0, seconds }) as ProgressEvent;

describe('agentProgress', () => {
  it('이벤트가 없으면 모두 waiting, 다시 시작하면(재작성) 다시 running', () => {
    expect(agentProgress([]).planner).toEqual({ status: 'waiting', seconds: null });

    const p = agentProgress([
      ev('start', 'planner'),
      ev('done', 'planner', 3),
      ev('start', 'planner'),
    ]);

    expect(p.planner.status).toBe('running');
  });
});

describe('parallelGain', () => {
  it('단계 시간의 합이 순서대로 했을 때의 시간이다', () => {
    const steps = [
      { agent: 'spending', step: '지출 분석', started_at: 1, seconds: 3, fallback: false },
      { agent: 'benefits', step: '혜택 탐색', started_at: 1, seconds: 10, fallback: false },
      { agent: 'planner', step: '플래너', started_at: 11, seconds: 4, fallback: false },
    ] as const;

    expect(parallelGain([...steps], 15)).toEqual({ total: 15, sequential: 17, agents: 3 });
  });
});

describe('toolCalls', () => {
  it('같은 도구를 여러 번 불러도 끝난 것부터 차례로 표시한다', () => {
    const t = (status: 'start' | 'done', tool: string) =>
      ({ status, agent: 'benefits', tool, at: 0, seconds: null }) as const;

    const calls = toolCalls([
      t('start', 'search_policies'),
      t('start', 'search_policies'),
      t('done', 'search_policies'),
    ]);

    expect(calls.benefits).toEqual([
      { tool: 'search_policies', status: 'done' },
      { tool: 'search_policies', status: 'start' },
    ]);
  });
});
