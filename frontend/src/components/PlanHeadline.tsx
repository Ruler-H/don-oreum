import type { CSSProperties } from 'react';
import type { HousingLoanOption, PolicySavingsOption, SavingsPlan } from '../api/types';
import { formatWon, productLabel } from '../lib/format';
import { emphasizeNumbers } from '../lib/emphasize';
import { MaturityBars } from './PolicySavingsCompare';
import { withJosa } from '../lib/josa';
import { useWhatIf } from '../hooks/useWhatIf';
import { WhatIfPanel } from './WhatIfPanel';

/** name 이 없으면(직접 입력) 'OO님,' 없이 시작한다 */
type Props = {
  name?: string;
  plan: SavingsPlan;
  policy?: PolicySavingsOption | null;
  /** 줄이는 대상: 거래 내역이 있으면 '새는 돈', 항목별 입력이면 '지출' */
  cut?: string;
};

const OVER_TEN_YEARS = '10년 넘게';
// '10년 넘게'(null) 오름의 높이 기준 개월
const OVER_TEN_YEARS_MONTHS = 120;

/**
 * 결과 맨 위 요약: 한 줄 결론(가장 큰 글씨, 숫자만 귤색) + 시나리오별 오름 높이 비교 + 목표선.
 * 숫자는 모두 백엔드 계산값 (current_pace_months·months_to_goal·loan_option). 높이만 화면에서 비율로 그린다.
 */
export function PlanHeadline({ name, plan, policy, cut = '새는 돈' }: Props) {
  if (plan.loan_option) {
    return <LoanHeadline name={name} plan={plan} loan={plan.loan_option} cut={cut} />;
  }
  return <GoalHeadline name={name} plan={plan} policy={policy} cut={cut} />;
}

function GoalHeadline({ name, plan, policy, cut }: Props & { cut: string }) {
  const goal = plan.goal;
  const planMonths = plan.achieves_goal ? goal.months : plan.months_to_goal;
  const known = plan.current_monthly_saving !== undefined; // 예전 저장 결과에는 없다
  const current = plan.current_pace_months ?? null;
  // 지금 속도가 계획보다 느릴 때만 비교한다 (10년 넘게 = 가장 느림)
  const compare =
    known && planMonths != null && (current === null || current > planMonths) ? current : undefined;
  const gap = goalGap(plan);
  // '만약에'를 움직이면 계획 오름 대신 바꿔 본 오름을 그린다 (숫자는 백엔드 값)
  const whatIf = useWhatIf(plan.what_if);
  const sim = whatIf.result;
  const pace = {
    label: '지금 속도',
    sub: `매달 ${formatWon(Math.max(0, plan.current_monthly_saving ?? 0))}`,
    months: compare ?? null,
  };

  return (
    <section className="headline" aria-labelledby="headline-title">
      <p className="headline__goal">
        {goal.description} · 목표 <span className="num">{formatWon(goal.target_amount)}</span>
      </p>
      <h2 id="headline-title" className="headline__title">
        {emphasizeNumbers(headlineText(name, plan, planMonths, compare, cut))}
      </h2>

      {sim ? (
        <PaceHills
          goalMonths={goal.months}
          rows={[
            ...(compare !== undefined ? [pace] : []),
            {
              label: '바꿔 보면',
              sub: `매달 ${formatWon(sim.monthly_deposit)}`,
              months: sim.months,
            },
          ]}
        />
      ) : (
        compare !== undefined &&
        planMonths != null && (
          <PaceHills
            goalMonths={goal.months}
            rows={[
              pace,
              {
                label: '계획대로',
                sub: `매달 ${formatWon(plan.monthly_saving_target)}`,
                months: planMonths,
              },
            ]}
          />
        )
      )}
      {/* 바꿔 보는 동안에는 계획 기준 차이 대신 아래 '만약에' 결과를 본다 */}
      {gap && !sim && <p className="headline__gap num">{gap}</p>}
      {/* 비교할 오름이 없으면(지금 속도로도 기간 안) 정부 기여금 적금 비교를 요약에 올린다 (바다) */}
      {compare === undefined && policy && policy.extra_amount > 0 && (
        <PolicyHighlight policy={policy} />
      )}
      {plan.what_if && <WhatIfPanel base={plan.what_if} whatIf={whatIf} cut={cut} />}
    </section>
  );
}

/** 요약 카드 속 '정부가 보태 주니 O원 더': 적금 구획의 비교를 한눈에 (숫자는 백엔드 값) */
export function PolicyHighlight({ policy }: { policy: PolicySavingsOption }) {
  return (
    <div className="headline__policy">
      <p className="headline__policy-lead">
        {policy.open_now ? '지금 신청할 수 있는' : '다음 모집 때 들 수 있는'}{' '}
        {withJosa(policy.name, '과')} 비교하면
      </p>
      <p className="headline__policy-extra">
        정부가 보태 주니 <em className="headline__num num">{formatWon(policy.extra_amount)}</em> 더
        많아요
      </p>
      {policy.contribution_condition && (
        <p className="headline__policy-lead num">기여금은 {policy.contribution_condition}</p>
      )}
      {policy.preferred_applied && (
        <p className="headline__policy-lead num">
          중소기업 재직이라 우대형 기여금 {formatWon(policy.government_contribution)} 포함
        </p>
      )}
      <MaturityBars
        option={policy}
        compare={productLabel(policy.compare_bank_name, policy.compare_product_name)}
        showDiff={false}
      />
      <a className="headline__policy-more" href="#savings">
        적금 비교 자세히 보기
      </a>
    </div>
  );
}

/**
 * 목표 기간과의 차이 ("목표 24개월보다 25개월 늦어요"). 기간 안에 닿으면 없다.
 * 개월 수는 백엔드 값(months_to_goal·goal.months)이고, 화면은 둘의 차이만 쓴다.
 */
function goalGap(plan: SavingsPlan): string | null {
  if (plan.achieves_goal) return null;
  return gapText('계획대로 하면', plan.goal.months, plan.months_to_goal);
}

function gapText(head: string, target: number, months: number | null | undefined): string | null {
  if (months == null) return `${head} 목표 ${target}개월 안에 닿지 않고 ${OVER_TEN_YEARS} 걸려요`;
  if (months <= target) return null;
  return `${head} 목표 ${target}개월보다 ${months - target}개월 늦어요`;
}

function greet(name: string | undefined): string {
  return name ? `${name}님, ` : '';
}

function headlineText(
  name: string | undefined,
  plan: SavingsPlan,
  planMonths: number | null | undefined,
  compare: number | null | undefined,
  cut: string,
): string {
  if (plan.achieves_goal && compare === undefined) {
    return `${greet(name)}계획대로 모으면 ${plan.goal.months}개월 안에 목표에 닿을 것으로 예상돼요`;
  }
  const after = plan.achieves_goal
    ? `${plan.goal.months}개월 안에`
    : planMonths
      ? `${planMonths}개월`
      : OVER_TEN_YEARS;
  if (compare === undefined) {
    return `${greet(name)}계획대로 모으면 목표까지 ${after} 걸릴 것으로 예상돼요`;
  }
  const before = compare === null ? OVER_TEN_YEARS : `${compare}개월`;
  return `${greet(name)}지금 속도면 ${before} → ${cut} 줄이고 적금 들면 ${after}`;
}

type HillRow = { label: string; sub: string; months: number | null };

/**
 * 시나리오별 목표까지 걸리는 개월을 오름 높이로 비교한다 (낮을수록 빨리 닿는다).
 * 목표 기간은 가로 점선이고, 선 아래(기간 안)에 들어오는 오름만 초록으로 칠한다.
 * 선을 넘는 오름은 넘친 부분을 옅은 점선으로 그리고 'N개월 늦음'을 붙인다
 * (높이 솟은 오름이 '목표를 넘어섰다'는 좋은 뜻으로 읽히지 않게).
 */
function PaceHills({ rows, goalMonths }: { rows: HillRow[]; goalMonths: number }) {
  const heights = rows.map((r) => r.months ?? OVER_TEN_YEARS_MONTHS);
  // 가장 높은 오름과 목표선이 모두 들어오게 (위에 개월 글자 자리를 남긴다)
  const scale = Math.max(...heights, goalMonths) * 1.3;
  const ratio = (months: number) => Math.max(0.06, months / scale);
  return (
    <div
      className="hills"
      style={{ '--goal': ratio(goalMonths), '--columns': rows.length } as CSSProperties}
    >
      <dl className="hills__list" aria-label="목표까지 걸리는 기간 비교">
        {rows.map((row, i) => {
          const within = row.months !== null && row.months <= goalMonths;
          // 오름 높이 가운데 목표선 아래 몫 (넘치는 오름만)
          const below = within ? 1 : Math.min(1, ratio(goalMonths) / ratio(heights[i]));
          return (
            <div key={row.label} className="hills__item" data-within={within}>
              <dt>
                {row.label} <span className="hills__sub num">{row.sub}</span>
              </dt>
              <dd style={{ '--height': ratio(heights[i]), '--below': below } as CSSProperties}>
                {!within && <Hill className="hills__hill hills__hill--over" />}
                <Hill className="hills__hill" />
                <span className="hills__value num">
                  {/* 색만으로 구분하지 않게 기간 안·밖을 글자로도 붙인다 */}
                  <span className={within ? 'hills__within' : 'hills__late'}>
                    {within ? '기간 안' : lateText(row.months, goalMonths)}
                  </span>
                  {row.months === null ? OVER_TEN_YEARS : `${row.months}개월`}
                </span>
              </dd>
            </div>
          );
        })}
      </dl>
      <p className="hills__goal" aria-hidden="true">
        <span className="num">목표 {goalMonths}개월</span>
      </p>
    </div>
  );
}

/** 목표 기간보다 늦는 개월 (차이만 화면에서 뺀다). 10년 넘게면 개월을 알 수 없어 '기간 밖' */
function lateText(months: number | null, goalMonths: number): string {
  return months === null ? '기간 밖' : `${months - goalMonths}개월 늦음`;
}

/** 아래가 넓고 꼭대기가 완만한 오름 (높이에 맞춰 늘어난다) */
function Hill({ className }: { className: string }) {
  return (
    <svg className={className} viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
      <path d="M0 100 C22 100 28 0 50 0 C72 0 78 100 100 100 Z" />
    </svg>
  );
}

/**
 * 보증금 목표 + 대출보증 시나리오: 대출 없이(지금 속도·적금만) vs 대출보증 + 적금.
 * 계획(plan.goal)은 이미 '직접 모을 돈' 기준이고, 숫자는 모두 백엔드 계산값.
 */
function LoanHeadline({
  name,
  plan,
  loan,
  cut,
}: {
  name: string | undefined;
  plan: SavingsPlan;
  loan: HousingLoanOption;
  cut: string;
}) {
  const house = loan.house_goal;
  const gap = gapText('대출보증 없이 적금만 하면', house.months, loan.months_without_loan);
  const whatIf = useWhatIf(plan.what_if);
  const sim = whatIf.result;
  return (
    <section className="headline" aria-labelledby="headline-title">
      <p className="headline__goal">
        {house.description} · 목표 <span className="num">{formatWon(house.target_amount)}</span>
      </p>
      <h2 id="headline-title" className="headline__title">
        {emphasizeNumbers(
          `${greet(name)}대출보증을 쓰면 직접 모을 ${formatWon(loan.own_amount)}은 ${loan.months_to_own}개월이면 모여요`,
        )}
      </h2>
      <PaceHills
        goalMonths={house.months}
        rows={[
          {
            label: '지금 속도 (대출 없이)',
            sub: `매달 ${formatWon(Math.max(0, plan.current_monthly_saving ?? 0))}`,
            months: loan.current_pace_without_loan ?? null,
          },
          {
            label: '적금만 (대출 없이)',
            sub: `보증금 ${formatWon(house.target_amount)}`,
            months: loan.months_without_loan ?? null,
          },
          sim
            ? {
                label: '바꿔 보면',
                sub: `직접 모을 돈 ${formatWon(sim.target_amount)} · 매달 ${formatWon(sim.monthly_deposit)}`,
                months: sim.months,
              }
            : {
                label: '대출보증 + 적금',
                sub: `직접 모을 돈 ${formatWon(loan.own_amount)} · 매달 ${formatWon(plan.monthly_saving_target)}`,
                months: loan.months_to_own,
              },
        ]}
      />
      {gap && <p className="headline__gap num">{gap}</p>}
      <div className="headline__loan">
        <p className="num">
          보증금 중 {formatWon(loan.loan_amount)}({loan.loan_ratio}%)을 대출로 마련하고{' '}
          {formatWon(loan.own_amount)}만 직접 모으는 계산이에요 ({loan.name}). 목표 {house.months}
          개월 안에 모여요.
        </p>
        {/* 계산 가정은 접어 둔다 (요약 칸을 짧게) */}
        <details className="headline__assume">
          <summary>계산 가정 보기</summary>
          <ul className="muted">
            {(loan.notes ?? []).map((n) => (
              <li key={n}>{n}</li>
            ))}
          </ul>
        </details>
      </div>
      {plan.what_if && (
        <WhatIfPanel
          base={plan.what_if}
          whatIf={whatIf}
          cut={cut}
          plannedLoanAmount={loan.loan_amount}
        />
      )}
    </section>
  );
}
