import type { GuardrailResult, UserPlan } from '../api/types';
import { agentLabel } from '../lib/agents';
import { withJosa } from '../lib/josa';

/** 이번 결과가 평소와 다르게 만들어졌을 때 알린다 (스냅샷, 일부 에이전트 대체) */
type Props = {
  plan: Pick<UserPlan, 'degraded'> & {
    source: string;
    guardrail?: Pick<GuardrailResult, 'issues'> | null;
  };
};

// 가드레일이 Gemini 문장 검사를 못 했을 때(실패·시간 초과) 백엔드가 남기는 경고
const LLM_CHECK_SKIPPED = 'LLM_CHECK_SKIPPED';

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
  const degraded = plan.degraded ?? [];
  // 가드레일은 대체돼도 규칙 검사는 한다. '기본 결과'가 아니라 무엇을 확인했는지 알린다
  const guardSkipped =
    degraded.includes('guardrail') ||
    (plan.guardrail?.issues ?? []).some((i) => i.rule_id === LLM_CHECK_SKIPPED);
  const others = degraded.filter((a) => a !== 'data' && a !== 'guardrail');
  if (!guardSkipped && others.length === 0) return null;
  return (
    <div className="notice" role="status">
      {others.length > 0 && (
        <p>
          {withJosa(others.map(agentLabel).join(', '), '은')} 시간이 오래 걸려 기본 결과로
          대신했어요.
        </p>
      )}
      {guardSkipped && (
        <p>
          가드레일의 AI 문장 검사가 늦어, 금지 표현·투자상품 언급·숫자 일치는 규칙 검사로
          확인했어요.
        </p>
      )}
    </div>
  );
}
