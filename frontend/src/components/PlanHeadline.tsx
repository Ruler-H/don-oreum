import type { HousingLoanOption, SavingsPlan } from '../api/types';
import { formatWon } from '../lib/format';

type Props = { name: string; plan: SavingsPlan };

const OVER_TEN_YEARS = '10년 넘게';

/**
 * 결과 맨 위 한 줄 요약: 지금 속도 → 계획대로 하면 목표까지 몇 개월.
 * 숫자는 모두 백엔드 계산값 (current_pace_months·months_to_goal). 막대 길이만 화면에서 비율로 그린다.
 */
export function PlanHeadline({ name, plan }: Props) {
  const goal = plan.goal;
  const planMonths = plan.achieves_goal ? goal.months : plan.months_to_goal;
  const known = plan.current_monthly_saving !== undefined; // 예전 저장 결과에는 없다
  const current = plan.current_pace_months ?? null;
  // 지금 속도가 계획보다 느릴 때만 비교한다 (10년 넘게 = 가장 느림)
  const compare =
    known && planMonths != null && (current === null || current > planMonths) ? current : undefined;
  // 보증금 목표: 전월세 대출보증을 쓰면 직접 모을 돈이 줄어 기간 안에 모인다 (백엔드 계산값)
  const loan = !plan.achieves_goal && plan.loan_option?.months_to_own ? plan.loan_option : null;
  const gap = goalGap(plan, Boolean(loan));

  return (
    <section className="headline" aria-labelledby="headline-title">
      <p className="headline__goal">
        {goal.description} · 목표 <span className="num">{formatWon(goal.target_amount)}</span>
      </p>
      <h2 id="headline-title" className="headline__title">
        {loan ? loanHeadline(name, loan) : headlineText(name, plan, planMonths, compare)}
      </h2>

      {compare !== undefined && planMonths != null && (
        <dl className="pace" aria-label="목표까지 걸리는 기간 비교">
          <PaceBar
            label="지금 속도"
            sub={`매달 ${formatWon(Math.max(0, plan.current_monthly_saving ?? 0))}`}
            months={compare}
            longest={compare ?? planMonths * 2}
          />
          <PaceBar
            label="계획대로"
            sub={`매달 ${formatWon(plan.monthly_saving_target)}`}
            months={planMonths}
            longest={compare ?? planMonths * 2}
            primary={!loan}
          />
          {loan?.months_to_own && (
            <PaceBar
              label="대출보증까지 쓰면"
              sub={`직접 모을 돈 ${formatWon(loan.own_amount)}`}
              months={loan.months_to_own}
              longest={compare ?? planMonths * 2}
              primary
            />
          )}
        </dl>
      )}
      {gap && <p className="headline__gap num">{gap}</p>}
      {loan && <LoanNote loan={loan} goalMonths={goal.months} />}
    </section>
  );
}

/**
 * 목표 기간과의 차이 ("목표 24개월보다 25개월 늦어요"). 기간 안에 닿으면 없다.
 * 개월 수는 백엔드 값(months_to_goal·goal.months)이고, 화면은 둘의 차이만 쓴다.
 */
function goalGap(plan: SavingsPlan, withLoan: boolean): string | null {
  if (plan.achieves_goal) return null;
  const head = withLoan ? '대출보증 없이 계획대로 하면' : '계획대로 하면';
  const target = plan.goal.months;
  const months = plan.months_to_goal;
  if (months == null) return `${head} 목표 ${target}개월 안에 닿지 않고 ${OVER_TEN_YEARS} 걸려요`;
  if (months <= target) return null;
  return `${head} 목표 ${target}개월보다 ${months - target}개월 늦어요`;
}

function headlineText(
  name: string,
  plan: SavingsPlan,
  planMonths: number | null | undefined,
  compare: number | null | undefined,
): string {
  if (plan.achieves_goal && compare === undefined) {
    return `${name}님, 계획대로 모으면 ${plan.goal.months}개월 안에 목표에 닿을 것으로 예상돼요`;
  }
  const after = plan.achieves_goal
    ? `${plan.goal.months}개월 안에`
    : planMonths
      ? `${planMonths}개월`
      : OVER_TEN_YEARS;
  if (compare === undefined) {
    return `${name}님, 계획대로 모으면 목표까지 ${after} 걸릴 것으로 예상돼요`;
  }
  const before = compare === null ? OVER_TEN_YEARS : `${compare}개월`;
  return `${name}님, 지금 속도면 ${before} → 새는 돈 줄이고 적금 들면 ${after}`;
}

type BarProps = {
  label: string;
  sub: string;
  months: number | null;
  longest: number;
  primary?: boolean;
};

function PaceBar({ label, sub, months, longest, primary }: BarProps) {
  const width = months === null ? 100 : Math.max(4, Math.round((months / longest) * 100));
  return (
    <div className={primary ? 'pace__row pace__row--primary' : 'pace__row'}>
      <dt>
        {label} <span className="muted num">{sub}</span>
      </dt>
      <dd>
        <span className="pace__bar" style={{ inlineSize: `${width}%` }} aria-hidden="true" />
        <span className="pace__value num">
          {months === null ? OVER_TEN_YEARS : `${months}개월`}
        </span>
      </dd>
    </div>
  );
}

function loanHeadline(name: string, loan: HousingLoanOption): string {
  return `${name}님, 대출보증을 쓰면 직접 모을 ${formatWon(loan.own_amount)}은 ${loan.months_to_own}개월이면 모여요`;
}

/** 대출보증을 반영한 계산의 내용과 가정 (갚아야 하는 돈이라는 점을 함께 알린다) */
function LoanNote({ loan, goalMonths }: { loan: HousingLoanOption; goalMonths: number }) {
  return (
    <div className="headline__loan">
      <p className="num">
        보증금 중 {formatWon(loan.loan_amount)}({loan.loan_ratio}%)을 대출로 마련하고{' '}
        {formatWon(loan.own_amount)}만 직접 모으는 계산이에요 ({loan.name}).{' '}
        {loan.within_goal
          ? `목표 ${goalMonths}개월 안에 모여요.`
          : `목표 ${goalMonths}개월보다 길어요.`}
      </p>
      <ul className="muted">
        {(loan.notes ?? []).map((n) => (
          <li key={n}>{n}</li>
        ))}
      </ul>
    </div>
  );
}
