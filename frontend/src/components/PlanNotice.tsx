import type { UserPlan } from '../api/types';
import { agentLabel } from '../lib/agents';

/** 이번 결과가 평소와 다르게 만들어졌을 때 알린다 (스냅샷, 일부 에이전트 대체) */
type Props = { plan: Pick<UserPlan, 'degraded'> & { source: string } };

export function PlanNotice({ plan }: Props) {
  if (plan.source === 'demo') {
    return (
      <p className="notice" role="status">
        데모 모드: 미리 만들어 둔 결과로 에이전트가 일하는 과정을 다시 보여 드려요.
      </p>
    );
  }
  if (plan.source === 'snapshot') {
    return (
      <p className="notice" role="status">
        지금은 연결이 불안정해 미리 확인해 둔 결과를 보여 드려요.
      </p>
    );
  }
  const degraded = (plan.degraded ?? []).filter((a) => a !== 'data');
  if (degraded.length === 0) return null;
  return (
    <p className="notice" role="status">
      {degraded.map(agentLabel).join(', ')}은(는) 시간이 오래 걸려 기본 결과로 대신했어요.
    </p>
  );
}
