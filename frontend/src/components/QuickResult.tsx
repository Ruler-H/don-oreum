import { useEffect, useRef } from 'react';
import type { QuickPlan } from '../api/types';
import type { StreamState } from '../hooks/useStreamed';
import { AgentActivity } from './AgentActivity';
import { BenefitsSection } from './BenefitsSection';
import { PlanNotice } from './PlanNotice';
import { SavingsSection } from './SavingsSection';

type Props = { state: StreamState<QuickPlan>; onRetry: () => void };

/** 직접 입력 모드 결과: 두 에이전트(혜택 탐색 ∥ 상품 비교)만 */
export function QuickResult({ state, onRetry }: Props) {
  const top = useRef<HTMLDivElement>(null);
  // 결과가 오면 폼 아래 결과로 화면을 옮긴다 (모바일에서 스크롤하지 않아도 보이게)
  useEffect(() => {
    if (state.status === 'success') top.current?.scrollIntoView?.({ behavior: 'smooth' });
  }, [state.status]);

  if (state.status === 'idle') return null;
  if (state.status === 'loading') {
    return (
      <>
        <p className="status" role="status">
          입력한 조건으로 청년 정책과 적금 상품을 동시에 살펴보고 있어요. 보통 15~25초 걸려요.
        </p>
        <AgentActivity events={state.events} tools={state.tools} only={['benefits', 'products']} />
      </>
    );
  }
  if (state.status === 'error') {
    return (
      <div className="status status--error" role="alert">
        <p>{state.message}</p>
        <button type="button" className="button" onClick={onRetry}>
          다시 시도
        </button>
      </div>
    );
  }
  const plan = state.data;
  return (
    <div ref={top}>
      <PlanNotice plan={{ source: plan.source, degraded: plan.degraded }} />
      <ul className="assumptions" aria-label="직접 입력이라 가정한 것">
        {plan.assumptions.map((a) => (
          <li key={a}>{a}</li>
        ))}
      </ul>
      <BenefitsSection benefits={plan.benefits} title="받을 수 있는 혜택" />
      <SavingsSection products={plan.products} title="맞는 적금" />
    </div>
  );
}
