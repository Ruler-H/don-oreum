import { useEffect, useRef, type CSSProperties } from 'react';
import type { QuickPlan, QuickPlanRequest, UserPlan } from '../api/types';
import type { StreamState } from '../hooks/useStreamed';
import { useStickyTop } from '../hooks/useStickyTop';
import { agentProgress, quickAgentDetails, type AgentStatus } from '../lib/agents';
import { formatRate, formatWon, productLabel } from '../lib/format';
import { emphasizeNumbers } from '../lib/emphasize';
import { asUserPlan, hasSpending } from '../lib/quick';
import { periodLabel, type SpendingValue } from '../lib/spending';
import {
  ICONS,
  LOADING_TEXT,
  PLAN_WAITING,
  STEP_DETAILS,
  STEP_LABELS,
  stepStatuses,
} from '../lib/steps';
import { AgentActivity, AgentSummary } from './AgentActivity';
import { AgentHandoffs } from './AgentHandoffs';
import { BenefitsSection } from './BenefitsSection';
import { OreumHero } from './OreumHero';
import { OreumSteps } from './OreumSteps';
import { PlanHeadline, PolicyHighlight } from './PlanHeadline';
import { EnrolledInGoalList } from './EnrolledInGoalList';
import { GuardrailReport } from './GuardrailReport';
import { PendingSection } from './PendingSection';
import { PlanNotice } from './PlanNotice';
import { PlanSection } from './PlanSection';
import { QuickForm } from './QuickForm';
import { SavingsSection } from './SavingsSection';
import { SpendingSection } from './SpendingSection';

type Props = {
  request: QuickPlanRequest | null;
  /** 폼에서 고른 지출 정보 (읽은 거래 내역 요약을 조건 줄에 보여 주고, 조건을 바꿀 때 되살린다) */
  spending: SpendingValue;
  /** 입력 폼을 보여 줄지 (처음, 또는 '조건 바꾸기') */
  editing: boolean;
  state: StreamState<QuickPlan>;
  onSubmit: (request: QuickPlanRequest, spending: SpendingValue) => void;
  onEdit: () => void;
  onRetry: () => void;
};

/**
 * 직접 입력 모드. 찾기 전에는 왼쪽 입력·오른쪽 안내, 찾기 시작하면 사람 결과와 같은 화면:
 * 왼쪽(따라오는 칸) 입력 조건·한 줄 요약·단계·진행 상황, 오른쪽 상세.
 * 지출 정보가 없으면 두 단계(혜택 찾기·적금 시작)만, 있으면 사람 결과와 같은 네 단계를 오른다.
 */
export function QuickView({ request, spending, editing, state, onSubmit, onEdit, onRetry }: Props) {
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
            initialSpending={spending}
          />
        </div>
        <div className="result__main">
          {/* 큰 화면 오른쪽 칸이 비어 보이지 않게 (모바일에서는 숨긴다) */}
          <p className="quick-result__idle">
            조건을 넣고 찾기를 누르면 받을 수 있는 혜택과 맞는 적금이 여기에 나와요. 거래 내역을
            올리면 샘플 사용자처럼 지출 점검과 이번 달 계획까지 나와요.
          </p>
        </div>
      </div>
    );
  }

  const full = hasSpending(request);
  // 줄이는 대상: 거래 내역은 '새는 돈', 항목별 입력은 거래가 없어 '지출' (앞의 '줄여 볼 지출'과 같게)
  const cut = request.category_spending?.length ? '지출' : '새는 돈';
  const data = state.status === 'success' ? state.data : null;
  const user = data ? asUserPlan(data) : null;
  const blocked = user?.guardrail.verdict === 'block';
  // 지출 정보를 넣었으면 사람 결과와 같은 화면 (지출 점검·계획까지)
  const plan = full ? null : data;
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
        <QuickConditions request={request} spending={spending} onEdit={onEdit} />
        {plan && <QuickHeadline plan={plan} />}
        {user && !blocked && (
          <PlanHeadline plan={user.plan} policy={user.products.policy_option} cut={cut} />
        )}

        {full ? (
          state.status === 'loading' ? (
            <OreumHero statuses={stepStatuses(agentProgress(state.events))} />
          ) : (
            <OreumSteps plan={user && !blocked ? user : null} events={null} />
          )
        ) : (
          <QuickSteps state={state} />
        )}

        {state.status === 'loading' && (
          <>
            <p className="status" role="status">
              {full
                ? '넣은 지출과 청년 정책, 적금 상품을 에이전트 여섯이 나눠 살펴보고 있어요. 보통 15~25초 걸려요.'
                : '입력한 조건으로 청년 정책과 적금 상품을 동시에 살펴보고 있어요. 보통 10초 안팎 걸려요.'}
            </p>
            <AgentActivity
              events={state.events}
              tools={state.tools}
              only={full ? undefined : ['benefits', 'products']}
              details={quickAgentDetails(!request.category_spending?.length)}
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

        {blocked && (
          <div className="status status--error" role="alert">
            <p>
              자동 점검에서 다시 확인이 필요한 내용이 나와 이번 계획은 보여 드리지 않아요. 잠시 뒤
              다시 시도하거나, 금융 상담 창구에서 상담을 받아 보세요.
            </p>
            <button type="button" className="button" onClick={onRetry}>
              다시 시도
            </button>
          </div>
        )}
      </div>

      <div className="result__main">
        {state.status === 'loading' && (
          <EarlyResults
            partials={state.partials}
            full={full}
            cut={cut}
            steps={stepStatuses(agentProgress(state.events))}
          />
        )}
        {plan && (
          <>
            <PlanNotice
              plan={{ source: plan.source, degraded: plan.degraded, guardrail: plan.guardrail }}
            />
            <AgentSummary
              steps={plan.steps}
              totalSeconds={plan.total_seconds}
              toolCount={plan.tool_calls.length}
            />
            <Assumptions items={plan.assumptions} />
            <EnrolledInGoalList quick={plan} />
            <BenefitsSection benefits={plan.benefits} title="받을 수 있는 혜택" />
            <SavingsSection products={plan.products} title="맞는 적금" />
          </>
        )}
        {data && user && !blocked && <FullResult quick={data} user={user} cut={cut} />}
      </div>
    </div>
  );
}

/** 지출 정보를 넣은 결과: 사람 결과와 같은 구획 + 직접 입력이라 가정한 것 */
function FullResult({ quick, user, cut }: { quick: QuickPlan; user: UserPlan; cut: string }) {
  return (
    <>
      <PlanNotice
        plan={{ source: user.source, degraded: user.degraded, guardrail: user.guardrail }}
      />
      <AgentSummary
        steps={user.steps}
        totalSeconds={user.total_seconds}
        toolCount={user.tool_calls.length}
      />
      <AgentHandoffs handoffs={quick.handoffs} />
      <Assumptions items={quick.assumptions} />
      <EnrolledInGoalList quick={quick} />
      <SpendingSection spending={user.spending} />
      <BenefitsSection benefits={user.benefits} />
      <SavingsSection products={user.products} cut={cut} />
      <PlanSection plan={user.plan} />
      <GuardrailReport guardrail={user.guardrail} />
    </>
  );
}

function Assumptions({ items }: { items: string[] }) {
  return (
    <ul className="assumptions" aria-label="직접 입력이라 가정한 것">
      {items.map((a) => (
        <li key={a}>{a}</li>
      ))}
    </ul>
  );
}

/** 입력한 조건 한 줄 + 다시 넣기 (사람 결과의 '누구의 한 달' 자리) */
function QuickConditions({
  request,
  spending,
  onEdit,
}: {
  request: QuickPlanRequest;
  spending: SpendingValue;
  onEdit: () => void;
}) {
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
    spendingLabel(request, spending),
    (request.enrolled_savings ?? []).map((e) => `${e.name} 가입 중`).join(' · '),
    request.other_savings_monthly
      ? `그 밖의 적금 월 ${formatWon(request.other_savings_monthly)}`
      : '',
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

function spendingLabel(request: QuickPlanRequest, spending: SpendingValue): string {
  if (request.transactions?.length && spending.statement) {
    return `거래 내역 ${periodLabel(spending.statement)}`;
  }
  if (request.category_spending?.length) return '항목별 지출 직접 입력';
  return '';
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

/** 먼저 끝난 단계의 결과 (모두 끝나면 최종 결과로 바뀐다) */
/**
 * 진행 중 오른쪽: 결과 자리를 처음부터 두고(지출 정보가 있으면 네 단계, 없으면 혜택·적금),
 * 먼저 끝난 단계는 그 자리에 결과로 바꾼다. 화면 배치가 바뀌지 않아 결과가 제자리에 채워진다.
 */
function EarlyResults({
  partials,
  full,
  cut,
  steps,
}: {
  partials: Extract<StreamState<QuickPlan>, { status: 'loading' }>['partials'];
  full: boolean;
  cut: string;
  steps: AgentStatus[];
}) {
  const benefitsTitle = full ? '2. 혜택 찾기' : '받을 수 있는 혜택';
  const savingsTitle = full ? '3. 적금 시작' : '맞는 적금';
  return (
    <>
      <p className="early-note">
        끝난 단계부터 이 자리에 먼저 보여 드려요.
        {full && ' 계획과 자동 점검이 끝나면 전체 결과로 바뀌어요.'}
      </p>
      {full &&
        (partials.spending ? (
          <SpendingSection spending={partials.spending} />
        ) : (
          <PendingSection
            title="1. 지출 점검"
            detail="입력한 지출로 저축 여력과 줄일 수 있는 돈이 여기에 나와요."
            status={steps[0]}
          />
        ))}
      {partials.benefits ? (
        <BenefitsSection benefits={partials.benefits} title={full ? undefined : benefitsTitle} />
      ) : (
        <PendingSection title={benefitsTitle} detail={STEP_DETAILS[1]} status={steps[1]} />
      )}
      {partials.products ? (
        <SavingsSection
          products={partials.products}
          title={full ? undefined : savingsTitle}
          cut={cut}
        />
      ) : (
        <PendingSection title={savingsTitle} detail={STEP_DETAILS[2]} status={steps[2]} />
      )}
      {full && (
        <PendingSection
          title="4. 이번 달 계획"
          detail={STEP_DETAILS[3]}
          status={steps[3]}
          waitingNote={PLAN_WAITING}
        />
      )}
    </>
  );
}
