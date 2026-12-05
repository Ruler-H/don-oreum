import type { Handoff } from '../api/types';
import { agentLabel } from '../lib/agents';

type Props = { handoffs: Handoff[] | undefined };

function stageLabel(stage: Handoff['source'] | Handoff['target']): string {
  return stage === 'response' ? '화면' : agentLabel(stage);
}

/**
 * 에이전트 협업 기록: 에이전트끼리 주고받은 데이터를 접힌 목록으로 (문장·숫자는 백엔드가 결과에서 만든다).
 * 멀티에이전트가 실제로 앞 단계 결과를 이어받아 계획을 만든다는 근거.
 */
export function AgentHandoffs({ handoffs }: Props) {
  if (!handoffs || handoffs.length === 0) return null; // 예전 결과
  return (
    <details className="handoffs">
      <summary>에이전트가 주고받은 데이터 보기</summary>
      <ol className="handoffs__list">
        {handoffs.map((h, i) => (
          <li key={i} className="handoffs__item" data-fallback={h.fallback}>
            <p className="handoffs__route">
              <span>{stageLabel(h.source)}</span>
              <span aria-hidden="true"> → </span>
              <span className="visually-hidden">에서 </span>
              <span>{stageLabel(h.target)}</span>
              <span className="handoffs__label"> · {h.label}</span>
              {h.fallback && <span className="handoffs__fallback"> · 기본 결과로 대신</span>}
            </p>
            <p className="handoffs__detail num">{h.detail}</p>
          </li>
        ))}
      </ol>
    </details>
  );
}
