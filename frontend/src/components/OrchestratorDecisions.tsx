import type { Decision } from '../api/types';
import { agentLabel } from '../lib/agents';

type Props = { decisions: Decision[] | undefined };

/**
 * 오케스트레이터 판단 기록: 순서는 고정이지만 앞 단계 결과를 보고 무엇을 켜고 껐는지
 * (대출 시나리오·정책 적금 비교·재작성·대체 결과 등). 문장은 백엔드가 결과 값으로 만든다.
 */
export function OrchestratorDecisions({ decisions }: Props) {
  if (!decisions || decisions.length === 0) return null; // 예전 결과
  const taken = decisions.filter((d) => d.taken).length;
  return (
    <details className="handoffs decisions">
      <summary>
        오케스트레이터가 내린 판단 {decisions.length}개 보기
        <span className="decisions__count num">
          {' '}
          (켬 {taken} · 건너뜀 {decisions.length - taken})
        </span>
      </summary>
      <p className="decisions__lead">
        에이전트 순서는 고정이지만, 앞 단계 결과를 보고 어떤 일을 할지는 매번 정해요.
      </p>
      <ol className="handoffs__list">
        {decisions.map((d) => (
          <li key={d.decision_id} className="handoffs__item decisions__item" data-taken={d.taken}>
            <p className="handoffs__route">
              <span className="decisions__mark">{d.taken ? '켬' : '건너뜀'}</span>
              {d.agent && <span className="handoffs__label"> · {agentLabel(d.agent)}</span>}
            </p>
            <p className="handoffs__detail num">
              {d.condition} → {d.action}
            </p>
          </li>
        ))}
      </ol>
    </details>
  );
}
