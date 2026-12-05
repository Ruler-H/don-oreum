import { useState, type FormEvent } from 'react';
import type { QuickPlanRequest } from '../api/types';
import {
  categoryInputs,
  chosenTransactions,
  fixedInputs,
  NO_SPENDING,
  statementSavingsMonthly,
  type SpendingValue,
} from '../lib/spending';
import {
  enrolledMan,
  fromEnrolled,
  missingStart,
  toEnrolled,
  type EnrolledValue,
} from '../lib/enrolled';
import { EnrolledSavingsInput } from './EnrolledSavingsInput';
import { SpendingInput } from './SpendingInput';

const REGIONS: QuickPlanRequest['region'][] = ['제주시', '서귀포시', '제주 외 지역'];
const TERMS = [6, 12, 24, 36];
const HOUSING: QuickPlanRequest['housing'][] = ['월세', '전세', '자가', '본가'];
const MARITAL: QuickPlanRequest['marital_status'][] = ['미혼', '기혼'];
const HOUSEHOLD = [1, 2, 3, 4, 5, 6];
type Employment = NonNullable<QuickPlanRequest['employment_type']>;
type CompanySize = NonNullable<QuickPlanRequest['company_size']>;
type Workplace = NonNullable<QuickPlanRequest['workplace_region']>;
const EMPLOYMENT: Employment[] = [
  '정규직',
  '계약직',
  '아르바이트',
  '프리랜서',
  '자영업',
  '학생',
  '미취업',
];
// 회사 규모·소재지는 회사에 다닐 때만 묻는다 (백엔드 quick.WORKING 과 같다)
const WORKING: Employment[] = ['정규직', '계약직', '아르바이트', '프리랜서'];
const COMPANY_SIZES: CompanySize[] = ['중소기업', '중견기업', '대기업', '공공기관'];
const WORKPLACES: Workplace[] = ['제주시', '서귀포시', '제주 외 지역'];
const NOT_CHOSEN = '';
const MAN = 10_000;
// 숫자 칸을 다 지웠을 때 0 으로 바꾸지 않는다 (0 이 남아 '033' 처럼 이어 붙는 문제)
type NumberField = number | '';
const toNumberField = (raw: string): NumberField => (raw === '' ? '' : Number(raw));

// 부스에서 바로 눌러 볼 수 있게 미리 채워 둔다
const DEFAULTS = {
  age: 27 as NumberField,
  region: '제주시' as QuickPlanRequest['region'],
  incomeMan: 250 as NumberField,
  goalMan: 600 as NumberField,
  months: 12,
  housing: '월세' as QuickPlanRequest['housing'],
  marital: '미혼' as QuickPlanRequest['marital_status'],
  household: 1,
  // 혜택의 '도내 중소기업 재직' 같은 조건을 판정하는 데 쓴다 (모르면 '선택 안 함')
  employment: '정규직' as Employment | typeof NOT_CHOSEN,
  company: '중소기업' as CompanySize | typeof NOT_CHOSEN,
  workplace: '제주시' as Workplace | typeof NOT_CHOSEN,
};

type Props = {
  onSubmit: (request: QuickPlanRequest, spending: SpendingValue) => void;
  busy: boolean;
  /** '조건 바꾸기'로 돌아왔을 때 직전에 넣은 값 */
  initial?: QuickPlanRequest | null;
  initialSpending?: SpendingValue;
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
    employment: r.employment_type ?? NOT_CHOSEN,
    company: r.company_size ?? NOT_CHOSEN,
    workplace: r.workplace_region ?? NOT_CHOSEN,
  };
}

/** 나이·지역·월 소득·저축 목표 (+ 선택: 지출 정보). 금액은 만 원 단위로 입력 */
export function QuickForm({ onSubmit, busy, initial, initialSpending }: Props) {
  const [form, setForm] = useState(() => (initial ? fromRequest(initial) : DEFAULTS));
  const [spending, setSpending] = useState<SpendingValue>(initialSpending ?? NO_SPENDING);
  const [reading, setReading] = useState(false);
  const [enrolled, setEnrolled] = useState<EnrolledValue>(() =>
    fromEnrolled(initial?.enrolled_savings),
  );
  const [otherMan, setOtherMan] = useState<number | undefined>(() =>
    initial?.other_savings_monthly ? initial.other_savings_monthly / MAN : undefined,
  );
  const [otherFromStatement, setOtherFromStatement] = useState(false);
  // 월 소득을 올린 통장 입금에서 채웠는지 (사용자가 고치면 안내를 거둔다)
  const [incomeFromStatement, setIncomeFromStatement] = useState(false);
  // 조건 바꾸기로 돌아왔을 때 넣었던 값이 있으면 펼쳐 둔다
  const [lifeOpen, setLifeOpen] = useState(Boolean(initial));
  const [spendOpen, setSpendOpen] = useState(
    (initialSpending?.mode ?? 'none') !== 'none' ||
      Boolean(initial?.enrolled_savings?.length || initial?.other_savings_monthly),
  );
  // 넣고 있는 적금 월 합계 (만 원, 항목별 입력의 남는 돈 미리 보기용)
  const committedMan = enrolledMan(enrolled) + (otherMan ?? 0);
  // 목표에 포함한다고 했으면 가입한 달이 있어야 쌓인 돈을 계산할 수 있다
  const noStart = missingStart(enrolled);

  // 새 거래 내역을 읽으면 적금·저축 이체 월평균(백엔드 값)으로 '그 밖의 적금'을 미리 채운다
  function changeSpending(next: SpendingValue) {
    const read = next.statement;
    const fresh = read !== spending.statement;
    const chose = !fresh && next.savings !== spending.savings;
    // 고른 적금 이체가 바뀌면 다시 채운다 (내역의 적금 이체 + 고른 이체, 백엔드 월평균의 합)
    if (read && ((fresh && read.saving_transfers_monthly) || chose)) {
      setOtherMan(statementSavingsMonthly(next) / MAN);
      setOtherFromStatement(true);
    }
    // 통장 내역이면 입금에서 찾은 월 수입(백엔드 값)으로 월 소득을 채운다 (만 원 단위 반올림)
    if (read && fresh && read.monthly_income) {
      set('incomeMan', Math.round(read.monthly_income / MAN));
      setIncomeFromStatement(true);
    }
    setSpending(next);
  }
  const categories = categoryInputs(spending.amounts);
  const transactions = chosenTransactions(spending);
  // 고른 방식의 지출 정보가 아직 없으면 제출할 수 없다
  const missing =
    (spending.mode === 'statement' && transactions.length === 0) ||
    (spending.mode === 'categories' && categories.length === 0);
  const set = <K extends keyof typeof DEFAULTS>(key: K, value: (typeof DEFAULTS)[K]) =>
    setForm((f) => ({ ...f, [key]: value }));

  const working = form.employment !== NOT_CHOSEN && WORKING.includes(form.employment);

  function submit(event: FormEvent) {
    event.preventDefault();
    onSubmit(
      {
        age: Number(form.age),
        region: form.region,
        monthly_income: Number(form.incomeMan) * MAN,
        goal_amount: Number(form.goalMan) * MAN,
        goal_months: form.months,
        housing: form.housing,
        marital_status: form.marital,
        household_size: form.household,
        employment_type: form.employment || null,
        company_size: working ? form.company || null : null,
        workplace_region: working ? form.workplace || null : null,
        transactions: spending.mode === 'statement' ? transactions : null,
        period_start:
          spending.mode === 'statement' ? (spending.statement?.period_start ?? null) : null,
        period_end: spending.mode === 'statement' ? (spending.statement?.period_end ?? null) : null,
        category_spending: spending.mode === 'categories' ? categories : null,
        fixed_costs: spending.mode === 'statement' ? fixedInputs(spending.fixed) : [],
        enrolled_savings: toEnrolled(enrolled),
        other_savings_monthly: Math.max(0, otherMan ?? 0) * MAN,
      },
      spending,
    );
  }

  return (
    <form className="quick" onSubmit={submit} aria-labelledby="quick-title">
      <h2 id="quick-title" className="section-title">
        내 조건으로 찾아보기
      </h2>
      <p className="muted">
        나이·사는 곳·소득·목표만 넣어도 샘플 사용자처럼 혜택·적금·이번 달 계획까지 만들어요.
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
          onChange={(e) => set('age', toNumberField(e.target.value))}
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
          aria-describedby={incomeFromStatement ? 'income-from-statement' : undefined}
          onChange={(e) => {
            set('incomeMan', toNumberField(e.target.value));
            setIncomeFromStatement(false);
          }}
        />
      </label>
      {incomeFromStatement && (
        <p id="income-from-statement" className="quick__from-file">
          올린 통장 입금(급여·회사·기관 입금·이자)에서 찾은 월 수입이에요. 다르면 고쳐 주세요.
        </p>
      )}
      <label className="quick__field">
        <span>목표 금액 (만 원)</span>
        <input
          type="number"
          inputMode="numeric"
          min={10}
          max={50000}
          required
          value={form.goalMan}
          onChange={(e) => set('goalMan', toNumberField(e.target.value))}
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

      {/* 처음 쓰는 사람에게 부담이 없게: 필수(나이·사는 곳·소득·목표)만 펼쳐 두고 나머지는 접는다 */}
      <details className="more" open={lifeOpen} onToggle={(e) => setLifeOpen(e.currentTarget.open)}>
        <summary className="more__summary">
          생활·직장 정보 더 넣기
          <span className="more__hint">주거·가구·회사를 넣으면 혜택 자격을 더 정확히 판정해요</span>
        </summary>
        <div className="more__body">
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
            <select
              value={form.household}
              onChange={(e) => set('household', Number(e.target.value))}
            >
              {HOUSEHOLD.map((n) => (
                <option key={n} value={n}>
                  {n}명
                </option>
              ))}
            </select>
          </label>

          <label className="quick__field">
            <span>고용 형태</span>
            <select
              value={form.employment}
              onChange={(e) => set('employment', e.target.value as typeof form.employment)}
            >
              <option value={NOT_CHOSEN}>선택 안 함</option>
              {EMPLOYMENT.map((t) => (
                <option key={t}>{t}</option>
              ))}
            </select>
          </label>
          {working && (
            <>
              <label className="quick__field">
                <span>회사 규모</span>
                <select
                  value={form.company}
                  onChange={(e) => set('company', e.target.value as typeof form.company)}
                >
                  <option value={NOT_CHOSEN}>모름</option>
                  {COMPANY_SIZES.map((c) => (
                    <option key={c}>{c}</option>
                  ))}
                </select>
              </label>
              <label className="quick__field">
                <span>회사 소재지</span>
                <select
                  value={form.workplace}
                  onChange={(e) => set('workplace', e.target.value as typeof form.workplace)}
                >
                  <option value={NOT_CHOSEN}>모름</option>
                  {WORKPLACES.map((w) => (
                    <option key={w}>{w}</option>
                  ))}
                </select>
              </label>
            </>
          )}
        </div>
      </details>

      <details
        className="more"
        open={spendOpen}
        onToggle={(e) => setSpendOpen(e.currentTarget.open)}
      >
        <summary className="more__summary">
          지출·적금 정보 더 넣기
          <span className="more__hint">
            거래 내역을 넣으면 가정 대신 실제 지출로 새는 돈까지 찾아요
          </span>
        </summary>
        <div className="more__body">
          <SpendingInput
            value={spending}
            onChange={changeSpending}
            onBusy={setReading}
            incomeMan={Number(form.incomeMan)}
            committedMan={committedMan}
            housing={form.housing}
          />

          <EnrolledSavingsInput
            value={enrolled}
            onChange={setEnrolled}
            other={otherMan}
            onOther={(man) => {
              setOtherMan(man);
              setOtherFromStatement(false);
            }}
            otherFromStatement={otherFromStatement}
            detected={
              spending.mode === 'statement' ? spending.statement?.detected_savings : undefined
            }
          />
        </div>
      </details>

      {missing && !reading && (
        <p className="spend__missing">
          {spending.mode === 'statement'
            ? spending.statement
              ? '지출로 볼 거래가 없어요. 빼 둔 출금 중 지출인 것을 체크해 주세요.'
              : '거래 내역 파일을 올리거나 지출 정보를 ‘넣지 않음’으로 바꿔 주세요.'
            : '한 항목 이상 지출을 넣어 주세요.'}
        </p>
      )}
      {noStart.length > 0 && (
        <p className="spend__missing">
          목표 금액에 포함할 {noStart.join('·')}의 가입한 달을 넣어 주세요.
        </p>
      )}
      <button
        type="submit"
        className="button"
        disabled={busy || reading || missing || noStart.length > 0}
      >
        {busy ? '찾는 중' : '지출 점검부터 계획까지 만들기'}
      </button>
    </form>
  );
}
