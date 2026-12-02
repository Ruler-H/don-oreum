import { useState, type FormEvent } from 'react';
import type { QuickPlanRequest } from '../api/types';

const REGIONS: QuickPlanRequest['region'][] = ['제주시', '서귀포시', '제주 외 지역'];
const TERMS = [6, 12, 24, 36];
const HOUSING: QuickPlanRequest['housing'][] = ['월세', '전세', '자가', '본가'];
const MARITAL: QuickPlanRequest['marital_status'][] = ['미혼', '기혼'];
const HOUSEHOLD = [1, 2, 3, 4, 5, 6];
const MAN = 10_000;

// 부스에서 바로 눌러 볼 수 있게 미리 채워 둔다
const DEFAULTS = {
  age: 27,
  region: '제주시' as QuickPlanRequest['region'],
  incomeMan: 250,
  goalMan: 600,
  months: 12,
  housing: '월세' as QuickPlanRequest['housing'],
  marital: '미혼' as QuickPlanRequest['marital_status'],
  household: 1,
};

type Props = {
  onSubmit: (request: QuickPlanRequest) => void;
  busy: boolean;
  /** '조건 바꾸기'로 돌아왔을 때 직전에 넣은 값 */
  initial?: QuickPlanRequest | null;
};

function fromRequest(r: QuickPlanRequest): typeof DEFAULTS {
  return {
    age: r.age,
    region: r.region,
    incomeMan: Math.round(r.monthly_income / MAN),
    goalMan: Math.round(r.goal_amount / MAN),
    months: r.goal_months,
    housing: r.housing,
    marital: r.marital_status,
    household: r.household_size,
  };
}

/** 거래 내역 없이 나이·지역·월 소득·저축 목표만 받는다. 금액은 만 원 단위로 입력 */
export function QuickForm({ onSubmit, busy, initial }: Props) {
  const [form, setForm] = useState(() => (initial ? fromRequest(initial) : DEFAULTS));
  const set = <K extends keyof typeof DEFAULTS>(key: K, value: (typeof DEFAULTS)[K]) =>
    setForm((f) => ({ ...f, [key]: value }));

  function submit(event: FormEvent) {
    event.preventDefault();
    onSubmit({
      age: form.age,
      region: form.region,
      monthly_income: form.incomeMan * MAN,
      goal_amount: form.goalMan * MAN,
      goal_months: form.months,
      housing: form.housing,
      marital_status: form.marital,
      household_size: form.household,
    });
  }

  return (
    <form className="quick" onSubmit={submit} aria-labelledby="quick-title">
      <h2 id="quick-title" className="section-title">
        내 조건으로 찾아보기
      </h2>
      <p className="muted">
        거래 내역 없이 몇 가지만으로 받을 수 있는 혜택과 맞는 적금을 찾아요. 주거·혼인·가구원 수를
        넣으면 혜택 자격을 더 정확히 판정해요.
      </p>

      <label className="quick__field">
        <span>나이 (만)</span>
        <input
          type="number"
          inputMode="numeric"
          min={15}
          max={39}
          required
          value={form.age}
          onChange={(e) => set('age', Number(e.target.value))}
        />
      </label>
      <label className="quick__field">
        <span>사는 곳</span>
        <select
          value={form.region}
          onChange={(e) => set('region', e.target.value as typeof form.region)}
        >
          {REGIONS.map((r) => (
            <option key={r}>{r}</option>
          ))}
        </select>
      </label>
      <label className="quick__field">
        <span>월 소득 (세후, 만 원)</span>
        <input
          type="number"
          inputMode="numeric"
          min={0}
          max={2000}
          required
          value={form.incomeMan}
          onChange={(e) => set('incomeMan', Number(e.target.value))}
        />
      </label>
      <label className="quick__field">
        <span>목표 금액 (만 원)</span>
        <input
          type="number"
          inputMode="numeric"
          min={10}
          max={50000}
          required
          value={form.goalMan}
          onChange={(e) => set('goalMan', Number(e.target.value))}
        />
      </label>
      <label className="quick__field">
        <span>목표 기간</span>
        <select value={form.months} onChange={(e) => set('months', Number(e.target.value))}>
          {TERMS.map((m) => (
            <option key={m} value={m}>
              {m}개월
            </option>
          ))}
        </select>
      </label>

      <label className="quick__field">
        <span>주거 형태</span>
        <select
          value={form.housing}
          onChange={(e) => set('housing', e.target.value as typeof form.housing)}
        >
          {HOUSING.map((h) => (
            <option key={h}>{h}</option>
          ))}
        </select>
      </label>
      <label className="quick__field">
        <span>혼인 여부</span>
        <select
          value={form.marital}
          onChange={(e) => set('marital', e.target.value as typeof form.marital)}
        >
          {MARITAL.map((m) => (
            <option key={m}>{m}</option>
          ))}
        </select>
      </label>
      <label className="quick__field">
        <span>가구원 수 (본인 포함)</span>
        <select value={form.household} onChange={(e) => set('household', Number(e.target.value))}>
          {HOUSEHOLD.map((n) => (
            <option key={n} value={n}>
              {n}명
            </option>
          ))}
        </select>
      </label>

      <button type="submit" className="button" disabled={busy}>
        {busy ? '찾는 중' : '혜택과 적금 찾기'}
      </button>
    </form>
  );
}
