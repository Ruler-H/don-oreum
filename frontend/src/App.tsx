import { useEffect, useRef, useState, type CSSProperties } from 'react';
import { flushSync } from 'react-dom';
import type { Partials, QuickPlanRequest } from './api/types';
import { AgentActivity, AgentSummary } from './components/AgentActivity';
import { AgentHandoffs } from './components/AgentHandoffs';
import { BenefitsSection } from './components/BenefitsSection';
import { Disclaimer } from './components/Disclaimer';
import { OreumSteps } from './components/OreumSteps';
import { PlanHeadline } from './components/PlanHeadline';
import { GuardrailReport } from './components/GuardrailReport';
import { Logo } from './components/Logo';
import { PendingSection } from './components/PendingSection';
import { PlanNotice } from './components/PlanNotice';
import { OreumHero } from './components/OreumHero';
import { PersonaPicker } from './components/PersonaPicker';
import { BoothQr } from './components/BoothQr';
import { ImpactSummary } from './components/ImpactSummary';
import { OrchestratorDecisions } from './components/OrchestratorDecisions';
import { PlanQuestions } from './components/PlanQuestions';
import { PlanSection } from './components/PlanSection';
import { QuickView } from './components/QuickView';
import { SavingsSection } from './components/SavingsSection';
import { SpendingSection } from './components/SpendingSection';
import { usePlan } from './hooks/usePlan';
import { useStickyTop } from './hooks/useStickyTop';
import { useQuickPlan } from './hooks/useQuickPlan';
import { agentProgress, type AgentStatus } from './lib/agents';
import { NO_SPENDING, type SpendingValue } from './lib/spending';
import { prefetchSnapshots } from './lib/snapshots';
import { PLAN_WAITING, STEP_DETAILS, stepStatuses } from './lib/steps';
import { findPersona, PERSONAS } from './personas';

const SITE_TITLE = '돈오름';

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
  const [quickSpending, setQuickSpending] = useState<SpendingValue>(NO_SPENDING);
  const [quickAttempt, setQuickAttempt] = useState(0);
  const [quickEditing, setQuickEditing] = useState(true);
  const state = usePlan(quickMode ? null : userId, attempt, demo);
  const quickState = useQuickPlan(quickMode ? quickRequest : null, quickAttempt);
  const persona = findPersona(userId);
  // 큰 화면 왼쪽 요약 칸: 늘 따라오되, 화면보다 길면 아래가 바닥에 닿은 뒤에 고정 (칸 안 스크롤 없음)
  const { ref: aside, top: asideTop } = useStickyTop();

  // 브라우저 탭 제목: 누구의 계획을 보고 있는지
  useEffect(() => {
    document.title = quickMode
      ? `내 조건으로 찾기 · ${SITE_TITLE}`
      : persona
        ? `${persona.name}님의 이번 달 계획 · ${SITE_TITLE}`
        : `${SITE_TITLE} · 제주 청년 머니 코치`;
  }, [persona, quickMode]);
  const result = useRef<HTMLDivElement>(null);

  // 페르소나를 고르면 진행 영역으로, 결과가 오면 맨 위 요약으로 화면을 옮긴다
  // (진행 상황이 화면 아래에서 시작돼 아무 일도 안 일어난 것처럼 보이지 않게)
  const planStatus = state.status;
  useEffect(() => {
    if (!userId || quickMode) return;
    if (planStatus === 'loading' || planStatus === 'success') {
      result.current?.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
    }
  }, [userId, attempt, quickMode, planStatus]);

  // 네트워크가 끊겨도 보여 줄 수 있게 페르소나 스냅샷을 미리 받아 둔다
  useEffect(() => {
    void prefetchSnapshots(PERSONAS.map((p) => p.id));
  }, []);

  function select(id: string) {
    if (id === userId && !quickMode) return;
    crossfade(() => {
      setQuickMode(false);
      setUserId(id);
    });
    replaceQuery({ user: id, mode: null });
  }

  function openQuick() {
    crossfade(() => {
      setQuickMode(true);
      setQuickEditing(true);
      setUserId(null);
    });
    replaceQuery({ user: null, mode: 'quick' });
  }

  return (
    <div className="page">
      <header className="header">
        <h1 className="header__title">
          <Logo className="header__logo" />
          <span>
            <span className="header__don">돈</span>오름
          </span>
        </h1>
        <p className="header__tagline">오름을 오르듯, 지출 점검부터 적금까지 한 걸음씩</p>
        <p className="header__note">합성 데이터 기반 데모 · 정보 제공용이며 금융 자문이 아닙니다</p>
        <BoothQr />
        {!persona && !quickMode && <OreumHero />}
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
          <QuickView
            request={quickRequest}
            spending={quickSpending}
            editing={quickEditing}
            state={quickState}
            onSubmit={(request, spending) => {
              setQuickRequest(request);
              setQuickSpending(spending);
              setQuickEditing(false);
            }}
            onEdit={() => setQuickEditing(true)}
            onRetry={() => setQuickAttempt((n) => n + 1)}
          />
        )}

        {persona && (
          <div ref={result} className="result">
            {/* 큰 화면에서는 왼쪽(요약·단계·진행 상황)과 오른쪽(상세) 2단, 모바일은 한 줄 흐름 */}
            <div
              ref={aside}
              className="result__aside"
              data-sticky={asideTop !== null}
              style={
                asideTop === null
                  ? undefined
                  : ({ '--aside-top': `${asideTop}px` } as CSSProperties)
              }
            >
              {state.status === 'success' && state.plan.guardrail.verdict !== 'block' && (
                <PlanHeadline
                  name={persona.name}
                  plan={state.plan.plan}
                  policy={state.plan.products.policy_option}
                />
              )}

              {state.status === 'loading' ? (
                // 기다리는 동안: 에이전트가 끝날 때마다 깃발이 오름을 한 칸씩 오른다
                <OreumHero statuses={stepStatuses(agentProgress(state.events))} />
              ) : (
                <OreumSteps
                  plan={
                    state.status === 'success' && state.plan.guardrail.verdict !== 'block'
                      ? state.plan
                      : null
                  }
                  events={null}
                />
              )}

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
                    자동 점검에서 다시 확인이 필요한 내용이 나와 이번 계획은 보여 드리지 않아요.
                    잠시 뒤 다시 시도하거나, 금융 상담 창구에서 상담을 받아 보세요.
                  </p>
                  <button type="button" className="button" onClick={() => setAttempt((n) => n + 1)}>
                    다시 시도
                  </button>
                </div>
              )}
            </div>

            <div className="result__main">
              {state.status === 'loading' && (
                <EarlyResults
                  partials={state.partials}
                  steps={stepStatuses(agentProgress(state.events))}
                />
              )}
              {state.status === 'success' && state.plan.guardrail.verdict !== 'block' && (
                <>
                  {/* 안내·처리 시간은 오른쪽 맨 위 (왼쪽 요약 칸을 짧게 해 화면에 붙어 따라오게) */}
                  <PlanNotice plan={state.plan} />
                  {state.plan.source !== 'snapshot' && (
                    <AgentSummary
                      steps={state.plan.steps}
                      totalSeconds={state.plan.total_seconds}
                      toolCount={state.plan.tool_calls.length}
                    />
                  )}
                  <AgentHandoffs handoffs={state.plan.handoffs} />
                  <OrchestratorDecisions decisions={state.plan.decisions} />
                  <ImpactSummary plan={state.plan} />
                  <SpendingSection spending={state.plan.spending} />
                  <BenefitsSection benefits={state.plan.benefits} />
                  <SavingsSection products={state.plan.products} />
                  <PlanSection plan={state.plan.plan} />
                  <PlanQuestions questions={state.plan.questions ?? []} />
                  <GuardrailReport guardrail={state.plan.guardrail} />
                </>
              )}
            </div>
          </div>
        )}
      </main>

      <Disclaimer
        lines={
          quickMode
            ? quickState.status === 'success'
              ? quickState.data.guardrail?.disclaimers
              : undefined
            : state.status === 'success'
              ? state.plan.guardrail.disclaimers
              : undefined
        }
      />
    </div>
  );
}

/**
 * 사람(또는 직접 입력)을 바꿀 때 기존 결과는 사라지고 새 결과가 들어오게 (View Transitions, 200ms).
 * 지원하지 않는 브라우저나 동작 줄이기 설정이면 바로 바꾼다.
 */
function crossfade(update: () => void) {
  const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? true;
  if (typeof document.startViewTransition !== 'function' || reduced) {
    update();
    return;
  }
  document.startViewTransition(() => flushSync(update));
}

/**
 * 진행 중 오른쪽: 네 단계 결과 자리를 처음부터 두고, 먼저 끝난 단계는 그 자리에 결과로 바꾼다
 * (계획·가드레일이 끝나면 최종 결과로 바뀐다). 화면 배치가 바뀌지 않아 결과가 제자리에 채워진다.
 */
function EarlyResults({ partials, steps }: { partials: Partials; steps: AgentStatus[] }) {
  return (
    <>
      <p className="early-note">
        끝난 단계부터 이 자리에 먼저 보여 드려요. 계획과 자동 점검이 끝나면 전체 결과로 바뀌어요.
      </p>
      {partials.spending ? (
        <SpendingSection spending={partials.spending} />
      ) : (
        <PendingSection title="1. 지출 점검" detail={STEP_DETAILS[0]} status={steps[0]} />
      )}
      {partials.benefits ? (
        <BenefitsSection benefits={partials.benefits} />
      ) : (
        <PendingSection title="2. 혜택 찾기" detail={STEP_DETAILS[1]} status={steps[1]} />
      )}
      {partials.products ? (
        <SavingsSection products={partials.products} />
      ) : (
        <PendingSection title="3. 적금 시작" detail={STEP_DETAILS[2]} status={steps[2]} />
      )}
      <PendingSection
        title="4. 이번 달 계획"
        detail={STEP_DETAILS[3]}
        status={steps[3]}
        waitingNote={PLAN_WAITING}
      />
    </>
  );
}
