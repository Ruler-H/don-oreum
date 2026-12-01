import { useState } from 'react';
import { AgentActivity, AgentSummary } from './components/AgentActivity';
import { BenefitsSection } from './components/BenefitsSection';
import { Disclaimer } from './components/Disclaimer';
import { OreumSteps } from './components/OreumSteps';
import { PersonaPicker } from './components/PersonaPicker';
import { PlanSection } from './components/PlanSection';
import { SavingsSection } from './components/SavingsSection';
import { SpendingSection } from './components/SpendingSection';
import { usePlan } from './hooks/usePlan';
import { findPersona, PERSONAS } from './personas';

/** ?user=u002 로 바로 열 수 있다 (시연·스크린샷용) */
function initialUser(): string | null {
  const id = new URLSearchParams(window.location.search).get('user');
  return findPersona(id) ? id : null;
}

export function App() {
  const [userId, setUserId] = useState<string | null>(initialUser);
  const [attempt, setAttempt] = useState(0);
  const state = usePlan(userId, attempt);
  const persona = findPersona(userId);

  function select(id: string) {
    setUserId(id);
    const url = new URL(window.location.href);
    url.searchParams.set('user', id);
    window.history.replaceState(null, '', url);
  }

  return (
    <div className="page">
      <header className="header">
        <h1 className="header__title">돈오름</h1>
        <p className="header__tagline">오름을 오르듯, 지출 점검부터 적금까지 한 걸음씩</p>
      </header>

      <main>
        <PersonaPicker personas={PERSONAS} selectedId={userId} onSelect={select} />

        {persona && (
          <>
            <OreumSteps
              plan={
                state.status === 'success' && state.plan.guardrail.verdict !== 'block'
                  ? state.plan
                  : null
              }
              events={state.status === 'loading' ? state.events : null}
            />

            {state.status === 'loading' && (
              <>
                <p className="status" role="status">
                  {persona.name}님의 거래 내역과 청년 정책, 적금 상품을 에이전트 여섯이 나눠
                  살펴보고 있어요. 보통 20~30초 걸려요.
                </p>
                <AgentActivity events={state.events} />
              </>
            )}

            {state.status === 'error' && (
              <div className="status status--error" role="alert">
                <p>{state.message}</p>
                <button type="button" className="button" onClick={() => setAttempt((n) => n + 1)}>
                  다시 시도
                </button>
              </div>
            )}

            {state.status === 'success' && state.plan.guardrail.verdict === 'block' && (
              <div className="status status--error" role="alert">
                <p>
                  자동 점검에서 다시 확인이 필요한 내용이 나와 이번 계획은 보여 드리지 않아요. 잠시
                  뒤 다시 시도하거나, 금융 상담 창구에서 상담을 받아 보세요.
                </p>
                <button type="button" className="button" onClick={() => setAttempt((n) => n + 1)}>
                  다시 시도
                </button>
              </div>
            )}

            {state.status === 'success' && state.plan.guardrail.verdict !== 'block' && (
              <>
                <AgentSummary steps={state.plan.steps} totalSeconds={state.plan.total_seconds} />
                <SpendingSection spending={state.plan.spending} />
                <BenefitsSection benefits={state.plan.benefits} />
                <SavingsSection products={state.plan.products} />
                <PlanSection plan={state.plan.plan} />
              </>
            )}
          </>
        )}
      </main>

      <Disclaimer
        lines={state.status === 'success' ? state.plan.guardrail.disclaimers : undefined}
      />
    </div>
  );
}
