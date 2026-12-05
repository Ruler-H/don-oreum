import { useId, type ReactNode } from 'react';
import type { WhatIfBase } from '../api/types';
import type { WhatIf } from '../hooks/useWhatIf';
import { formatWon } from '../lib/format';

const DEPOSIT_STEP = 10_000;
const LOAN_STEP = 5;

type Props = {
  base: WhatIfBase;
  whatIf: WhatIf;
  /** 줄이는 대상: '새는 돈' 또는 '지출' (항목별 입력) */
  cut: string;
  /** 계획의 대출 금액 (슬라이더를 움직이기 전 표시용, 백엔드 값) */
  plannedLoanAmount?: number;
};

/**
 * 요약 카드의 '만약에': 줄이는 비율·매달 적금액·대출 비율을 바꿔 목표까지 걸리는 기간을 본다.
 * 숫자는 모두 백엔드 계산값 (POST /api/what-if). 위의 계획 문장·할 일은 바뀌지 않는다.
 */
export function WhatIfPanel({ base, whatIf, cut, plannedLoanAmount }: Props) {
  const { params, result } = whatIf;
  const cutPercent = params.cut ?? base.planned_cut_percent;
  const cutAmount = result?.cut_amount ?? base.planned_cut;
  const maxDeposit = result?.max_deposit ?? base.planned_max_deposit;
  const deposit = params.deposit ?? result?.monthly_deposit ?? base.planned_deposit;
  const loan = base.loan;
  const loanRatio = params.loan ?? loan?.ratio;
  const loanAmount = result?.loan_amount ?? plannedLoanAmount;
  // 적금액을 직접 정하지 않았는데 계획과 달라졌으면, 줄이는 비율을 따라 움직였다고 알린다
  const followed =
    params.deposit === null && result !== null && result.monthly_deposit !== base.planned_deposit;
  const depositHint = !followed
    ? undefined
    : result.monthly_deposit > base.planned_deposit
      ? `계획보다 더 줄인 돈만큼 적금에 더 넣었어요 (계획 ${formatWon(base.planned_deposit)})`
      : `덜 줄여 남는 돈만큼만 적금에 넣었어요 (계획 ${formatWon(base.planned_deposit)})`;

  return (
    <div className="whatif" aria-labelledby="whatif-title">
      <p id="whatif-title" className="whatif__title">
        만약에 바꿔 보면
      </p>

      {base.leak_total > 0 && (
        <Slider
          label={`${cut} 줄이기`}
          value={cutPercent}
          shown={`${cutPercent}% · 매달 ${formatWon(cutAmount)}`}
          valueText={`${cutPercent}%`}
          min={0}
          max={100}
          step={1}
          onChange={whatIf.setCut}
        />
      )}

      <Slider
        label="매달 적금"
        value={Math.min(deposit, maxDeposit)}
        shown={formatWon(Math.min(deposit, maxDeposit))}
        min={DEPOSIT_STEP}
        max={Math.max(DEPOSIT_STEP, maxDeposit)}
        step={DEPOSIT_STEP}
        disabled={maxDeposit < DEPOSIT_STEP}
        hint={depositHint}
        onChange={whatIf.setDeposit}
      />

      {loan && loanRatio !== undefined && (
        <Slider
          label="대출 비율"
          value={loanRatio}
          shown={`${loanRatio}%${loanAmount !== undefined ? ` · ${formatWon(loanAmount)}` : ''}`}
          valueText={`${loanRatio}%`}
          min={loan.min_ratio}
          max={loan.max_ratio}
          step={LOAN_STEP}
          onChange={whatIf.setLoan}
        />
      )}

      <WhatIfOutcome whatIf={whatIf} loan={Boolean(loan)} />

      <p className="whatif__note">
        계산 예시예요. 추천 적금의 금리·기간은 그대로 두고, 월 한도를 넘는 돈은 이자 없이 셌어요. 위
        계획은 바뀌지 않아요.
      </p>
    </div>
  );
}

function WhatIfOutcome({ whatIf, loan }: { whatIf: WhatIf; loan: boolean }) {
  const { result, touched, failed } = whatIf;
  if (!touched) return null;
  return (
    <div className="whatif__outcome" role="status">
      {failed ? (
        <p>지금은 다시 계산하지 못했어요. 잠시 뒤 다시 움직여 보세요.</p>
      ) : (
        result && <p className="num">{outcomeText(result, loan)}</p>
      )}
      <button type="button" className="whatif__reset" onClick={whatIf.reset}>
        계획으로 되돌리기
      </button>
    </div>
  );
}

function outcomeText(r: NonNullable<WhatIf['result']>, loan: boolean): string {
  const head = loan ? `직접 모을 ${formatWon(r.target_amount)}은` : '목표까지';
  if (r.months == null) return `${head} 10년 넘게 걸려요`;
  if (r.within) return `${head} ${r.months}개월, 목표 ${r.deadline_months}개월 안에 닿아요`;
  return `${head} ${r.months}개월, 목표 ${r.deadline_months}개월보다 ${r.months - r.deadline_months}개월 늦어요`;
}

type SliderProps = {
  label: string;
  value: number;
  /** 라벨 오른쪽에 보이는 값 (금액은 백엔드 값) */
  shown: ReactNode;
  valueText?: string;
  min: number;
  max: number;
  step: number;
  disabled?: boolean;
  /** 슬라이더 아래 안내 한 줄 (값이 저절로 바뀐 이유 등) */
  hint?: string;
  onChange: (value: number) => void;
};

/** 이름·현재 값·슬라이더 한 줄. 라벨은 htmlFor 로 잇는다 (label 안에 output 을 넣으면 output 이 라벨 대상이 된다) */
function Slider({
  label,
  value,
  shown,
  valueText,
  min,
  max,
  step,
  disabled,
  hint,
  onChange,
}: SliderProps) {
  const id = useId();
  return (
    <div className="whatif__field">
      <div className="whatif__label">
        <label htmlFor={id}>{label}</label>
        <output htmlFor={id} className="num">
          {shown}
        </output>
      </div>
      <input
        id={id}
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        disabled={disabled}
        aria-valuetext={valueText ?? (typeof shown === 'string' ? shown : undefined)}
        aria-describedby={hint ? `${id}-hint` : undefined}
        onChange={(e) => onChange(Number(e.target.value))}
      />
      {hint && (
        <p id={`${id}-hint`} className="whatif__hint">
          {hint}
        </p>
      )}
    </div>
  );
}
