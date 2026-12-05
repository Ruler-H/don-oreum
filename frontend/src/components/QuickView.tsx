import { useEffect, useRef, type CSSProperties } from 'react';
import type { QuickPlan, QuickPlanRequest, UserPlan } from '../api/types';
import type { StreamState } from '../hooks/useStreamed';
import { useStickyTop } from '../hooks/useStickyTop';
import { agentProgress, quickAgentDetails, type AgentStatus } from '../lib/agents';
import { formatWon } from '../lib/format';
import { asUserPlan, hasSpending } from '../lib/quick';
import { periodLabel, type SpendingValue } from '../lib/spending';
import { PLAN_WAITING, STEP_DETAILS, stepStatuses } from '../lib/steps';
import { AgentActivity, AgentSummary } from './AgentActivity';
import { AgentHandoffs } from './AgentHandoffs';
import { BenefitsSection } from './BenefitsSection';
import { OreumHero } from './OreumHero';
import { OreumSteps } from './OreumSteps';
import { PlanHeadline } from './PlanHeadline';
import { EnrolledInGoalList } from './EnrolledInGoalList';
import { GuardrailReport } from './GuardrailReport';
import { PendingSection } from './PendingSection';
import { PlanNotice } from './PlanNotice';
import { ImpactSummary } from './ImpactSummary';
import { OrchestratorDecisions } from './OrchestratorDecisions';
import { PlanQuestions } from './PlanQuestions';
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
 * 지출 정보가 없어도 사람 결과와 같은 네 단계를 오른다 (저축 여력은 소득의 절반으로 가정).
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
            조건을 넣고 찾기를 누르면 샘플 사용자처럼 지출 점검·혜택·적금·이번 달 계획이 여기에
            나와요. 거래 내역을 올리면 실제 지출로 새는 돈까지 찾아요.
          </p>
        </div>
      </div>
    );
  }

  // 줄이는 대상: 거래 내역은 '새는 돈', 항목별 입력은 거래가 없어 '지출' (앞의 '줄여 볼 지출'과 같게)
  const cut = request.category_spending?.length ? '지출' : '새는 돈';
  const data = state.status === 'success' ? state.data : null;
  const user = data ? asUserPlan(data) : null;
  const blocked = user?.guardrail.verdict === 'block';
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
        {user && !blocked && (
          <PlanHeadline plan={user.plan} policy={user.products.policy_option} cut={cut} />
        )}

        {state.status === 'loading' ? (
          <OreumHero statuses={stepStatuses(agentProgress(state.events))} />
        ) : (
          <OreumSteps plan={user && !blocked ? user : null} events={null} />
        )}

        {state.status === 'loading' && (
          <>
            <p className="status" role="status">
              {hasSpending(request)
                ? '넣은 지출과 청년 정책, 적금 상품을 에이전트 여섯이 나눠 살펴보고 있어요. 보통 15~25초 걸려요.'
                : '입력한 조건과 청년 정책, 적금 상품을 에이전트 여섯이 나눠 살펴보고 있어요. 지출은 소득의 절반을 모은다고 가정해요. 보통 15~25초 걸려요.'}
            </p>
            <AgentActivity
              events={state.events}
              tools={state.tools}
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
            given={hasSpending(request)}
            cut={cut}
            steps={stepStatuses(agentProgress(state.events))}
          />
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
      <OrchestratorDecisions decisions={quick.decisions} />
      <ImpactSummary plan={user} />
      <Assumptions items={quick.assumptions} />
      <EnrolledInGoalList quick={quick} />
      <SpendingSection spending={user.spending} />
      <BenefitsSection benefits={user.benefits} />
      <SavingsSection products={user.products} cut={cut} />
      <PlanSection plan={user.plan} />
      <PlanQuestions questions={quick.questions ?? []} />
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
    request.fixed_costs?.length
      ? `계좌이체 고정비 월 ${formatWon(request.fixed_costs.reduce((sum, f) => sum + f.monthly_amount, 0))} 직접 입력`
      : '',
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

/**
 * 진행 중 오른쪽: 결과 자리를 처음부터 두고(지출 정보가 있으면 네 단계, 없으면 혜택·적금),
 * 먼저 끝난 단계는 그 자리에 결과로 바꾼다. 화면 배치가 바뀌지 않아 결과가 제자리에 채워진다.
 */
function EarlyResults({
  partials,
  given,
  cut,
  steps,
}: {
  partials: Extract<StreamState<QuickPlan>, { status: 'loading' }>['partials'];
  /** 지출 정보를 넣었는지 (없으면 저축 여력을 가정한다) */
  given: boolean;
  cut: string;
  steps: AgentStatus[];
}) {
  return (
    <>
      <p className="early-note">
        끝난 단계부터 이 자리에 먼저 보여 드려요. 계획과 자동 점검이 끝나면 전체 결과로 바뀌어요.
      </p>
      {partials.spending ? (
        <SpendingSection spending={partials.spending} />
      ) : (
        <PendingSection
          title="1. 지출 점검"
          detail={
            given
              ? '입력한 지출로 저축 여력과 줄일 수 있는 돈이 여기에 나와요.'
              : '지출 정보가 없어 소득의 절반을 저축 여력으로 잡아 여기에 보여 드려요.'
          }
          status={steps[0]}
        />
      )}
      {partials.benefits ? (
        <BenefitsSection benefits={partials.benefits} />
      ) : (
        <PendingSection title="2. 혜택 찾기" detail={STEP_DETAILS[1]} status={steps[1]} />
      )}
      {partials.products ? (
        <SavingsSection products={partials.products} cut={cut} />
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
