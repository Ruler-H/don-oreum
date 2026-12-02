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
  // 찾기 시작할 때·결과가 왔을 때 폼 아래로 화면을 옮긴다 (모바일에서 스크롤하지 않아도 보이게)
  useEffect(() => {
    if (state.status === 'loading' || state.status === 'success') {
      top.current?.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
    }
  }, [state.status]);

  if (state.status === 'idle') {
    // 큰 화면 오른쪽 칸이 비어 보이지 않게 (모바일에서는 숨긴다)
    return (
      <p className="quick-result__idle">
        조건을 넣고 ‘혜택과 적금 찾기’를 누르면 받을 수 있는 혜택과 맞는 적금이 여기에 나와요.
      </p>
    );
  }
  return (
    <div ref={top} className="quick-result">
      <Body state={state} onRetry={onRetry} />
    </div>
  );
}

function Body({ state, onRetry }: Props) {
  if (state.status === 'idle') return null;
  if (state.status === 'loading') {
    return (
      <>
        <p className="status" role="status">
          입력한 조건으로 청년 정책과 적금 상품을 동시에 살펴보고 있어요. 보통 10초 안팎 걸려요.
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
    <>
      <PlanNotice plan={{ source: plan.source, degraded: plan.degraded }} />
      <ul className="assumptions" aria-label="직접 입력이라 가정한 것">
        {plan.assumptions.map((a) => (
          <li key={a}>{a}</li>
        ))}
      </ul>
      <BenefitsSection benefits={plan.benefits} title="받을 수 있는 혜택" />
      <SavingsSection products={plan.products} title="맞는 적금" />
    </>
  );
}
