import { useEffect, useState } from 'react';
import type { QuickPlanRequest } from './api/types';
import { AgentActivity, AgentSummary } from './components/AgentActivity';
import { BenefitsSection } from './components/BenefitsSection';
import { Disclaimer } from './components/Disclaimer';
import { OreumSteps } from './components/OreumSteps';
import { PlanNotice } from './components/PlanNotice';
import { PersonaPicker } from './components/PersonaPicker';
import { PlanSection } from './components/PlanSection';
import { QuickForm } from './components/QuickForm';
import { QuickResult } from './components/QuickResult';
import { SavingsSection } from './components/SavingsSection';
import { SpendingSection } from './components/SpendingSection';
import { usePlan } from './hooks/usePlan';
import { useQuickPlan } from './hooks/useQuickPlan';
import { prefetchSnapshots } from './lib/snapshots';
import { findPersona, PERSONAS } from './personas';

/** ?user=u002 · ?mode=quick 으로 바로 열 수 있다 (시연·스크린샷용) */
function initialUser(): string | null {
  const id = new URLSearchParams(window.location.search).get('user');
  return findPersona(id) ? id : null;
}

/** ?demo=1: 데모 모드 (저장한 결과를 진행 애니메이션과 함께 재생). 페르소나를 바꿔도 유지 */
function initialDemo(): boolean {
  return new URLSearchParams(window.location.search).get('demo') === '1';
}

function initialQuick(): boolean {
  return new URLSearchParams(window.location.search).get('mode') === 'quick';
}

function replaceQuery(params: Record<string, string | null>) {
  const url = new URL(window.location.href);
  for (const [k, v] of Object.entries(params)) {
    if (v === null) url.searchParams.delete(k);
    else url.searchParams.set(k, v);
  }
  window.history.replaceState(null, '', url);
}

export function App() {
  const [quickMode, setQuickMode] = useState(initialQuick);
  const [demo] = useState(initialDemo);
  const [userId, setUserId] = useState<string | null>(() =>
    initialQuick() ? null : initialUser(),
  );
  const [attempt, setAttempt] = useState(0);
  const [quickRequest, setQuickRequest] = useState<QuickPlanRequest | null>(null);
  const [quickAttempt, setQuickAttempt] = useState(0);
  const state = usePlan(quickMode ? null : userId, attempt, demo);
  const quickState = useQuickPlan(quickMode ? quickRequest : null, quickAttempt);
  const persona = findPersona(userId);

  // 네트워크가 끊겨도 보여 줄 수 있게 페르소나 스냅샷을 미리 받아 둔다
  useEffect(() => {
    void prefetchSnapshots(PERSONAS.map((p) => p.id));
  }, []);

  function select(id: string) {
    setQuickMode(false);
    setUserId(id);
    replaceQuery({ user: id, mode: null });
  }

  function openQuick() {
    setQuickMode(true);
    setUserId(null);
    replaceQuery({ user: null, mode: 'quick' });
  }

  return (
    <div className="page">
      <header className="header">
        <h1 className="header__title">돈오름</h1>
        <p className="header__tagline">오름을 오르듯, 지출 점검부터 적금까지 한 걸음씩</p>
        <p className="header__note">합성 데이터 기반 데모 · 정보 제공용이며 금융 자문이 아닙니다</p>
      </header>

      <main>
        <PersonaPicker
          personas={PERSONAS}
          selectedId={userId}
          onSelect={select}
          quickSelected={quickMode}
          onQuick={openQuick}
        />

        {quickMode && (
          <>
            <QuickForm onSubmit={setQuickRequest} busy={quickState.status === 'loading'} />
            <QuickResult state={quickState} onRetry={() => setQuickAttempt((n) => n + 1)} />
          </>
        )}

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
                  살펴보고 있어요. {demo ? '데모 모드라 금방 끝나요.' : '보통 15~20초 걸려요.'}
                </p>
                <AgentActivity events={state.events} tools={state.tools} />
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
                <PlanNotice plan={state.plan} />
                {state.plan.source !== 'snapshot' && (
                  <AgentSummary
                    steps={state.plan.steps}
                    totalSeconds={state.plan.total_seconds}
                    toolCount={state.plan.tool_calls.length}
                  />
                )}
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
