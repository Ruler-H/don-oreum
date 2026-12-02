import { useEffect, useRef, type CSSProperties } from 'react';
import type { QuickPlan, QuickPlanRequest } from '../api/types';
import type { StreamState } from '../hooks/useStreamed';
import { useStickyTop } from '../hooks/useStickyTop';
import { agentProgress, type AgentStatus } from '../lib/agents';
import { formatRate, formatWon, productLabel } from '../lib/format';
import { emphasizeNumbers } from '../lib/emphasize';
import { ICONS, LOADING_TEXT, STEP_LABELS } from '../lib/steps';
import { AgentActivity, AgentSummary } from './AgentActivity';
import { BenefitsSection } from './BenefitsSection';
import { PolicyHighlight } from './PlanHeadline';
import { PlanNotice } from './PlanNotice';
import { QuickForm } from './QuickForm';
import { SavingsSection } from './SavingsSection';

type Props = {
  request: QuickPlanRequest | null;
  /** 입력 폼을 보여 줄지 (처음, 또는 '조건 바꾸기') */
  editing: boolean;
  state: StreamState<QuickPlan>;
  onSubmit: (request: QuickPlanRequest) => void;
  onEdit: () => void;
  onRetry: () => void;
};

/**
 * 직접 입력 모드. 찾기 전에는 왼쪽 입력·오른쪽 안내, 찾기 시작하면 사람 결과와 같은 화면:
 * 왼쪽(따라오는 칸) 입력 조건·한 줄 요약·단계·진행 상황, 오른쪽 상세.
 * 거래 내역이 없어 두 단계(혜택 찾기·적금 시작)만 오른다.
 */
export function QuickView({ request, editing, state, onSubmit, onEdit, onRetry }: Props) {
  const top = useRef<HTMLDivElement>(null);
  const { ref: aside, top: asideTop } = useStickyTop();
  const showForm = editing || !request;

  // 찾기 시작할 때·결과가 왔을 때 결과 맨 위로 (모바일에서 스크롤하지 않아도 보이게)
  useEffect(() => {
    if (showForm) return;
    if (state.status === 'loading' || state.status === 'success') {
      top.current?.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
    }
  }, [state.status, showForm]);

  if (showForm) {
    return (
      <div className="result result--quick">
        <div className="result__aside">
          <QuickForm
            onSubmit={onSubmit}
            busy={state.status === 'loading' && !editing}
            initial={request}
          />
        </div>
        <div className="result__main">
          {/* 큰 화면 오른쪽 칸이 비어 보이지 않게 (모바일에서는 숨긴다) */}
          <p className="quick-result__idle">
            조건을 넣고 ‘혜택과 적금 찾기’를 누르면 받을 수 있는 혜택과 맞는 적금이 여기에 나와요.
          </p>
        </div>
      </div>
    );
  }

  const plan = state.status === 'success' ? state.data : null;
  return (
    <div ref={top} className="result result--quick">
      <div
        ref={aside}
        className="result__aside"
        data-sticky={asideTop !== null}
        style={
          asideTop === null ? undefined : ({ '--aside-top': `${asideTop}px` } as CSSProperties)
        }
      >
        <QuickConditions request={request} onEdit={onEdit} />
        {plan && <QuickHeadline plan={plan} />}
        <QuickSteps state={state} />

        {state.status === 'loading' && (
          <>
            <p className="status" role="status">
              입력한 조건으로 청년 정책과 적금 상품을 동시에 살펴보고 있어요. 보통 10초 안팎 걸려요.
            </p>
            <AgentActivity
              events={state.events}
              tools={state.tools}
              only={['benefits', 'products']}
            />
          </>
        )}

        {state.status === 'error' && (
          <div className="status status--error" role="alert">
            <p>{state.message}</p>
            <button type="button" className="button" onClick={onRetry}>
              다시 시도
            </button>
          </div>
        )}
      </div>

      <div className="result__main">
        {state.status === 'loading' && <EarlyResults partials={state.partials} />}
        {plan && (
          <>
            <PlanNotice plan={{ source: plan.source, degraded: plan.degraded }} />
            <AgentSummary
              steps={plan.steps}
              totalSeconds={plan.total_seconds}
              toolCount={plan.tool_calls.length}
            />
            <ul className="assumptions" aria-label="직접 입력이라 가정한 것">
              {plan.assumptions.map((a) => (
                <li key={a}>{a}</li>
              ))}
            </ul>
            <BenefitsSection benefits={plan.benefits} title="받을 수 있는 혜택" />
            <SavingsSection products={plan.products} title="맞는 적금" />
          </>
        )}
      </div>
    </div>
  );
}

/** 입력한 조건 한 줄 + 다시 넣기 (사람 결과의 '누구의 한 달' 자리) */
function QuickConditions({ request, onEdit }: { request: QuickPlanRequest; onEdit: () => void }) {
  const parts = [
    `${request.age}세`,
    request.region,
    `월 소득 ${formatWon(request.monthly_income)}`,
    request.housing,
    request.marital_status,
    `${request.household_size}인 가구`,
    // 회사: '제주시 중소기업 정규직'처럼 아는 것만
    [request.workplace_region, request.company_size, request.employment_type]
      .filter(Boolean)
      .join(' '),
  ].filter(Boolean);
  return (
    <div className="quick-cond">
      <p className="quick-cond__text num">
        <span className="quick-cond__label">입력한 조건</span> {parts.join(' · ')}
      </p>
      <button type="button" className="quick-cond__edit" onClick={onEdit}>
        조건 바꾸기
      </button>
    </div>
  );
}

/** 결과 맨 위 한 줄 요약 (숫자는 모두 백엔드 값: 추천 적금의 월 납입액·기간·만기 수령액) */
function QuickHeadline({ plan }: { plan: QuickPlan }) {
  const products = plan.products;
  const pick = products.candidates.find(
    (c) => c.product_code === products.recommended_product_code,
  );
  const policy = products.policy_option;
  const title = pick
    ? `매달 ${formatWon(pick.monthly_deposit)}씩 ${productLabel(pick.bank_name, pick.product_name)}에 넣으면 ${pick.save_term_months}개월 뒤 ${formatWon(pick.expected_maturity_amount)}을 받을 것으로 예상돼요`
    : '입력한 조건에 맞는 적금을 찾지 못했어요. 받을 수 있는 혜택을 먼저 확인해 보세요';
  return (
    <section className="headline" aria-labelledby="headline-title">
      <p className="headline__goal">
        {plan.goal.description} · 목표{' '}
        <span className="num">{formatWon(plan.goal.target_amount)}</span>
      </p>
      <h2 id="headline-title" className="headline__title">
        {emphasizeNumbers(title)}
      </h2>
      {policy && policy.extra_amount > 0 && <PolicyHighlight policy={policy} />}
    </section>
  );
}

// 거래 내역이 없어 혜택 찾기(2단계)·적금 시작(3단계)만 오른다
const QUICK_STEPS = [
  { id: 'benefits', index: 1, agent: 'benefits' },
  { id: 'savings', index: 2, agent: 'products' },
] as const;

/** 사람 결과의 오름 단계와 같은 모양 (두 칸) */
function QuickSteps({ state }: { state: StreamState<QuickPlan> }) {
  const progress = state.status === 'loading' ? agentProgress(state.events) : null;
  const plan = state.status === 'success' ? state.data : null;
  const status = (agent: 'benefits' | 'products'): AgentStatus =>
    plan ? 'done' : (progress?.[agent].status ?? 'waiting');
  const detail = (id: 'benefits' | 'savings'): string => {
    if (!plan) return '';
    if (id === 'benefits') {
      const possible = plan.benefits.benefits.filter((b) => b.eligibility !== 'ineligible');
      return `혜택 ${possible.length}개`;
    }
    const pick = plan.products.candidates.find(
      (c) => c.product_code === plan.products.recommended_product_code,
    );
    return pick ? formatRate(pick.expected_rate) : '적금 없음';
  };
  return (
    <nav className="steps" aria-label="오름 단계">
      <ol className="steps__list" data-count={QUICK_STEPS.length}>
        {QUICK_STEPS.map((step, i) => {
          const s = status(step.agent);
          return (
            <li
              key={step.id}
              className="steps__item"
              data-status={s}
              style={{ '--step': i } as CSSProperties}
            >
              <span className="steps__mark">
                <span className="steps__index num">{i + 1}</span>
                <svg
                  className="steps__icon"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.8"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  aria-hidden="true"
                >
                  <path d={ICONS[step.index]} />
                </svg>
              </span>
              {plan ? (
                <a href={`#${step.id}`} className="steps__label">
                  {STEP_LABELS[step.index]}
                </a>
              ) : (
                <span className="steps__label">{STEP_LABELS[step.index]}</span>
              )}
              <span className="steps__detail">{plan ? detail(step.id) : LOADING_TEXT[s]}</span>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

/** 먼저 끝난 단계의 결과 (두 에이전트가 모두 끝나면 최종 결과로 바뀐다) */
function EarlyResults({
  partials,
}: {
  partials: Extract<StreamState<QuickPlan>, { status: 'loading' }>['partials'];
}) {
  if (!partials.benefits && !partials.products) {
    return <p className="early-note">혜택 탐색과 상품 비교가 끝나면 여기에 결과가 나와요.</p>;
  }
  return (
    <>
      <p className="early-note">끝난 단계부터 먼저 보여 드려요.</p>
      {partials.benefits && (
        <BenefitsSection benefits={partials.benefits} title="받을 수 있는 혜택" />
      )}
      {partials.products && <SavingsSection products={partials.products} title="맞는 적금" />}
    </>
  );
}
