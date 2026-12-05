import { useEffect, useRef, useState, type ChangeEvent } from 'react';
import { ApiError } from '../api/client';
import { previewStatement, uploadStatements } from '../api/plan';
import type { Statement } from '../api/types';
import { formatWon } from '../lib/format';
import {
  CATEGORY_FIELDS,
  chosenTransactions,
  FIXED_FIELDS,
  fixedMan,
  periodLabel,
  INCOME_KINDS,
  SET_ASIDE_REASONS,
  shortDate,
  type SpendingMode,
  type SpendingValue,
} from '../lib/spending';

const MODES: { mode: SpendingMode; label: string; hint: string }[] = [
  {
    mode: 'none',
    label: '넣지 않음',
    hint: '소득의 절반을 모을 수 있다고 가정하고 지출 점검부터 계획까지 만들어요.',
  },
  {
    mode: 'statement',
    label: '거래 내역 파일',
    hint: '통장 내역이면 입금에서 월 수입도 찾아요. 샘플 사용자와 똑같이 새는 돈을 찾고 이번 달 계획까지 만들어요.',
  },
  {
    mode: 'categories',
    label: '항목별로 입력',
    hint: '저축 여력과 계획을 만들어요. 새는 돈 찾기는 거래 내역이 있어야 해요.',
  },
];
const MAN = 10_000;
const ACCEPT = '.csv,.xlsx,.xls';

type Props = {
  value: SpendingValue;
  onChange: (value: SpendingValue) => void;
  /** 입력한 월 소득과 넣고 있는 적금 (만 원): 항목별 입력의 남는 돈 미리 보기용 */
  incomeMan?: number;
  committedMan?: number;
  /** 고른 주거 형태 (월세인데 내역에 월세가 없으면 알린다) */
  housing?: string;
  /** 파일을 읽는 중인지 (읽는 동안 제출을 막는다) */
  onBusy: (busy: boolean) => void;
};

/** 직접 입력 모드의 지출 정보: 넣지 않음 / 거래 내역 파일 / 항목별 한 달 지출 */
export function SpendingInput({
  value,
  onChange,
  onBusy,
  incomeMan = 0,
  committedMan = 0,
  housing,
}: Props) {
  const hint = MODES.find((m) => m.mode === value.mode)?.hint;
  return (
    <fieldset className="spend">
      <legend className="visually-hidden">지출 정보</legend>
      <div className="spend__modes" role="radiogroup" aria-label="지출 정보">
        {MODES.map((m) => (
          <label key={m.mode} className="spend__mode" data-checked={value.mode === m.mode}>
            <input
              type="radio"
              name="spending-mode"
              value={m.mode}
              checked={value.mode === m.mode}
              onChange={() => onChange({ ...value, mode: m.mode })}
            />
            {m.label}
          </label>
        ))}
      </div>
      <p className="spend__hint">{hint}</p>

      {value.mode === 'statement' && (
        <StatementPicker
          value={value}
          onChange={(patch) => onChange({ ...value, ...patch })}
          onBusy={onBusy}
          incomeMan={incomeMan}
          committedMan={committedMan}
          housing={housing}
        />
      )}

      {value.mode === 'categories' && (
        <div className="spend__grid">
          {CATEGORY_FIELDS.map(({ category, label }) => (
            <label key={category} className="quick__field">
              <span>{label}</span>
              <input
                type="number"
                inputMode="numeric"
                min={0}
                max={2000}
                placeholder="0"
                value={value.amounts[category] ?? ''}
                onChange={(e) =>
                  onChange({
                    ...value,
                    amounts: {
                      ...value.amounts,
                      [category]: e.target.value === '' ? undefined : Number(e.target.value),
                    },
                  })
                }
              />
            </label>
          ))}
          <p className="spend__unit">한 달 기준, 만 원 단위</p>
          <CategoryTotal
            amounts={value.amounts}
            incomeMan={incomeMan}
            committedMan={committedMan}
          />
        </div>
      )}
    </fieldset>
  );
}

function StatementPicker({
  value,
  onChange,
  onBusy,
  incomeMan,
  committedMan,
  housing,
}: {
  value: SpendingValue;
  onChange: (patch: Partial<SpendingValue>) => void;
  onBusy: (busy: boolean) => void;
  incomeMan: number;
  committedMan: number;
  housing?: string;
}) {
  const { statement } = value;
  const [busy, setBusy] = useState<'upload' | 'preview' | null>(null);
  const [error, setError] = useState<string | null>(null);
  const controller = useRef<AbortController | null>(null);

  // 화면을 떠나면 읽던 요청을 취소한다
  useEffect(() => () => controller.current?.abort(), []);

  /** 요청 하나를 돌린다 (앞 요청은 취소, 도는 동안 제출을 막는다) */
  async function run(kind: 'upload' | 'preview', work: (signal: AbortSignal) => Promise<void>) {
    controller.current?.abort();
    const current = new AbortController();
    controller.current = current;
    setBusy(kind);
    onBusy(true);
    setError(null);
    try {
      await work(current.signal);
    } catch (e: unknown) {
      if (current.signal.aborted) return;
      setError(
        e instanceof ApiError && e.status === 422
          ? e.message
          : kind === 'upload'
            ? '파일을 읽지 못했어요. 잠시 뒤 다시 시도해 주세요.'
            : '월평균을 다시 계산하지 못했어요. 잠시 뒤 다시 시도해 주세요.',
      );
      if (kind === 'upload')
        onChange({ statement: null, included: [], savings: [], preview: null });
    } finally {
      if (!current.signal.aborted) {
        setBusy(null);
        onBusy(false);
      }
    }
  }

  function pick(event: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(event.target.files ?? []);
    event.target.value = ''; // 같은 파일을 다시 골라도 읽도록
    if (files.length === 0) return;
    void run('upload', async (signal) => {
      const read = await uploadStatements(files, signal);
      onChange({ statement: read, included: [], savings: [], preview: null });
    });
  }

  /** 빼 둔 출금을 지출에 넣거나 다시 뺀다 → 서버가 월평균을 다시 낸다 */
  function toggle(txId: string, include: boolean) {
    if (!statement) return;
    const included = include
      ? [...value.included, txId]
      : value.included.filter((id) => id !== txId);
    const next = { ...value, included };
    const txs = chosenTransactions(next);
    if (included.length === 0 || txs.length === 0) {
      onChange({ included, preview: null });
      return;
    }
    void run('preview', async (signal) => {
      onChange({ included, preview: await previewStatement(txs, statement, signal) });
    });
  }

  /** 적금일 수 있는 이체를 적금으로 고르거나 거둔다 (지출 월평균은 그대로, 넣고 있는 적금만 바뀐다) */
  function chooseSaving(key: string, saving: boolean) {
    onChange({
      savings: saving ? [...value.savings, key] : value.savings.filter((k) => k !== key),
    });
  }

  return (
    <div className="statement">
      <p className="statement__help">
        카드사·은행 앱이나 홈페이지에서 최근 1~3개월 이용 내역을 엑셀(.xls·.xlsx)이나 CSV 로
        내려받아 올려 주세요. 카드와 통장 내역을 함께 올려도 돼요 (3개까지). 파일은 분석에만 쓰고
        저장하지 않아요.
      </p>
      <label className="statement__pick">
        <input
          type="file"
          accept={ACCEPT}
          multiple
          onChange={pick}
          disabled={busy === 'upload'}
          aria-describedby="statement-status"
        />
        <span className="button button--secondary">
          {statement ? '다른 파일 고르기' : '파일 고르기'}
        </span>
      </label>
      <a
        className="statement__sample"
        href={`${import.meta.env.BASE_URL}samples/card-sample.csv`}
        download
      >
        예시 파일 받기 (합성 데이터)
      </a>

      <div id="statement-status" aria-live="polite">
        {busy === 'upload' && (
          <p className="statement__status">파일을 읽고 가맹점을 분류하는 중이에요…</p>
        )}
        {error && (
          <p className="statement__error" role="alert">
            {error}
          </p>
        )}
        {statement && busy !== 'upload' && (
          <StatementSummary
            value={value}
            statement={statement}
            recalculating={busy === 'preview'}
            onToggle={toggle}
            onSaving={chooseSaving}
            onFixed={(fixed) => onChange({ fixed })}
            incomeMan={incomeMan}
            committedMan={committedMan}
            housing={housing}
          />
        )}
      </div>
    </div>
  );
}

/** 읽은 내역 요약 + 빼 둔 출금 (숫자는 모두 백엔드 값) */
function StatementSummary({
  value,
  statement,
  recalculating,
  onToggle,
  onSaving,
  onFixed,
  incomeMan,
  committedMan,
  housing,
}: {
  value: SpendingValue;
  statement: Statement;
  recalculating: boolean;
  onToggle: (txId: string, include: boolean) => void;
  onSaving: (key: string, saving: boolean) => void;
  onFixed: (fixed: SpendingValue['fixed']) => void;
  incomeMan: number;
  committedMan: number;
  housing?: string;
}) {
  const shown = value.preview ?? statement;
  const top = shown.categories.slice(0, 3);
  const count = chosenTransactions(value).length;
  const included = new Set(value.included);
  const setAside = statement.set_aside ?? [];
  return (
    <div className="statement__summary num">
      <p className="statement__files">{statement.files.join(', ')}</p>
      <p>
        {periodLabel(statement)} · 지출 {count}건
      </p>
      <FixedCosts
        statement={statement}
        fixed={value.fixed}
        onChange={onFixed}
        rentMissing={housing === '월세' && !shown.categories.some((c) => c.category === '주거')}
      />
      <MoneyFlow
        statement={statement}
        spending={shown.monthly_spending}
        fixedMan={fixedMan(value.fixed)}
        incomeMan={incomeMan}
        committedMan={committedMan}
        recalculating={recalculating}
      />
      {top.length > 0 && (
        <p className="statement__top">
          많이 쓴 곳: {top.map((c) => `${c.category} ${formatWon(c.monthly_amount)}`).join(', ')}
        </p>
      )}
      {(statement.skipped_count > 0 || !statement.time_known) && (
        <p className="statement__note">
          {statement.skipped_count > 0 &&
            `취소·카드대금·저축 이체 등 ${statement.skipped_count}건은 지출에서 뺐어요. `}
          {!statement.time_known && '결제 시각이 없어 심야 지출은 판정하지 않아요.'}
        </p>
      )}

      <SavingCandidates statement={statement} chosen={value.savings} onSaving={onSaving} />

      {setAside.length > 0 && (
        <fieldset className="aside-tx">
          <legend className="aside-tx__title">지출에서 빼 둔 출금</legend>
          <p className="statement__note">
            대출 상환·보증금·내 다른 계좌로 보낸 돈처럼 소비가 아닐 수 있는 출금이에요. 매달 내는
            원리금처럼 실제로 나가는 고정 지출이면 넣어 주세요.
          </p>
          <ul className="aside-tx__list">
            {setAside.map(({ tx, reason }) => (
              <li key={tx.tx_id}>
                <label className="aside-tx__item">
                  <input
                    type="checkbox"
                    checked={included.has(tx.tx_id)}
                    disabled={recalculating}
                    onChange={(e) => onToggle(tx.tx_id, e.target.checked)}
                  />
                  <span className="aside-tx__what">
                    {shortDate(tx.tx_at)} {tx.merchant}
                    <span className="aside-tx__reason">{SET_ASIDE_REASONS[reason]}</span>
                  </span>
                  <span className="aside-tx__amount">{formatWon(tx.amount)}</span>
                </label>
              </li>
            ))}
          </ul>
          <p className="statement__note">체크하면 지출에 넣어요.</p>
        </fieldset>
      )}
    </div>
  );
}

/**
 * 카드 내역에 없는 계좌이체 고정비 (월세·관리비, 보험, 그 밖). 넣은 금액은 그 항목 지출로 더한다.
 * 카드 내역뿐이면 꼭 넣어 달라고, 통장 내역이 있으면 두 번 빼지 않게 알린다.
 */
function FixedCosts({
  statement,
  fixed,
  onChange,
  rentMissing,
}: {
  statement: Statement;
  fixed: SpendingValue['fixed'];
  onChange: (fixed: SpendingValue['fixed']) => void;
  rentMissing: boolean;
}) {
  const bank = statement.bank_included ?? false;
  return (
    <fieldset className="aside-tx fixed-costs">
      <legend className="aside-tx__title">계좌이체로 나가는 고정비</legend>
      <p className="statement__note" data-warn={!bank}>
        {bank
          ? '통장 내역에서 이미 나간 고정비는 넣지 마세요 (두 번 빠져요). 통장 밖에서 내는 것만 넣어 주세요.'
          : '카드 내역에는 월세·보험처럼 계좌이체로 나가는 돈이 빠져 있어요. 넣지 않으면 남는 돈이 실제보다 많게 나와요.'}
      </p>
      {rentMissing && !fixed['주거'] && (
        <p className="statement__error" role="status">
          주거 형태가 월세인데 내역에 월세가 없어요. 월세·관리비를 넣어 주세요.
        </p>
      )}
      <div className="spend__grid">
        {FIXED_FIELDS.map(({ category, label }) => (
          <label key={category} className="quick__field">
            <span>{label} (월, 만 원)</span>
            <input
              type="number"
              inputMode="numeric"
              min={0}
              max={2000}
              placeholder="0"
              value={fixed[category] ?? ''}
              onChange={(e) =>
                onChange({
                  ...fixed,
                  [category]: e.target.value === '' ? undefined : Number(e.target.value),
                })
              }
            />
          </label>
        ))}
      </div>
    </fieldset>
  );
}

/**
 * 적금일 수 있는 이체 (계좌로 보낸 만 원 단위 금액): 사용자가 적금인지 골라 준다.
 * 고르면 '그 밖의 적금·저축'에 더해 저축 여력에서 빼고, 안 고르면 지금처럼 지출에서만 빼 둔다.
 */
function SavingCandidates({
  statement,
  chosen,
  onSaving,
}: {
  statement: Statement;
  chosen: string[];
  onSaving: (key: string, saving: boolean) => void;
}) {
  const candidates = statement.saving_candidates ?? [];
  if (candidates.length === 0) return null;
  const picked = new Set(chosen);
  return (
    <fieldset className="aside-tx saving-pick">
      <legend className="aside-tx__title">적금일 수 있는 이체 {candidates.length}건</legend>
      <p className="statement__note">
        다른 계좌로 딱 떨어지는 금액을 보냈어요. 적금·저축이면 골라 주세요. 고른 금액은 ‘넣고 있는
        적금’으로 보고 저축 여력에서 빼요. 고르지 않으면 지출에서만 빼 둬요.
      </p>
      <ul className="aside-tx__list">
        {candidates.map((c) => (
          <li key={c.key}>
            <label className="aside-tx__item">
              <input
                type="checkbox"
                checked={picked.has(c.key)}
                onChange={(e) => onSaving(c.key, e.target.checked)}
              />
              <span className="aside-tx__what">
                {shortDate(c.last_at)} {c.recipient}
                <span className="aside-tx__reason">
                  {c.auto_debit ? '자동이체' : '이체'}
                  {c.count > 1 ? ` · ${c.count}번` : ''} · 월 {formatWon(c.monthly_amount)}
                </span>
              </span>
              <span className="aside-tx__amount">{formatWon(c.amount)}</span>
            </label>
          </li>
        ))}
      </ul>
    </fieldset>
  );
}

/**
 * 항목별 입력 중 실시간 합계와 남는 돈. 사용자가 넣은 값을 더하는 입력 미리 보기라
 * 결과 숫자(저축 여력 등)는 제출 뒤 백엔드 값을 쓴다.
 */
function CategoryTotal({
  amounts,
  incomeMan,
  committedMan,
}: {
  amounts: SpendingValue['amounts'];
  incomeMan: number;
  committedMan: number;
}) {
  const totalMan = Object.values(amounts).reduce<number>((sum, man) => sum + (man ?? 0), 0);
  const leftMan = incomeMan - totalMan - committedMan;
  return (
    <p className="spend__total num" aria-live="polite">
      <span>
        지출 합계 <strong>{formatWon(totalMan * MAN)}</strong>
      </span>
      <span>
        {leftMan >= 0 ? '남는 돈 ' : '모자란 돈 '}
        <strong className="spend__left" data-short={leftMan < 0}>
          {formatWon(Math.abs(leftMan) * MAN)}
        </strong>
        {committedMan > 0 && <span className="muted"> (넣고 있는 적금 빼고)</span>}
      </span>
    </p>
  );
}

/**
 * 거래 내역으로 본 한 달: 월 수입(통장 입금에서 찾은 값, 월 소득 칸) · 월 지출 · 남는 돈.
 * 남는 돈은 입력 미리 보기라 화면에서 뺀다 (제출 뒤 저축 여력은 백엔드 값).
 */
function MoneyFlow({
  statement,
  spending: fromFile,
  fixedMan,
  incomeMan,
  committedMan,
  recalculating,
}: {
  statement: Statement;
  spending: number;
  /** 직접 넣은 계좌이체 고정비 (만 원) */
  fixedMan: number;
  incomeMan: number;
  committedMan: number;
  recalculating: boolean;
}) {
  const incomes = statement.incomes ?? [];
  const spending = fromFile + fixedMan * MAN;
  const left = incomeMan * MAN - spending - committedMan * MAN;
  return (
    <div className="statement__flow">
      <dl className="statement__flow-list">
        <div>
          <dt>월 수입</dt>
          <dd>{formatWon(incomeMan * MAN)}</dd>
        </div>
        <div>
          <dt>월 지출</dt>
          <dd>{recalculating ? '계산 중' : formatWon(spending)}</dd>
        </div>
        <div>
          <dt>{left >= 0 ? '남는 돈' : '모자란 돈'}</dt>
          <dd className="spend__left" data-short={left < 0}>
            {formatWon(Math.abs(left))}
          </dd>
        </div>
      </dl>
      {(committedMan > 0 || fixedMan > 0) && (
        <p className="statement__note">
          {fixedMan > 0 && '월 지출에 직접 넣은 고정비를 더했어요. '}
          {committedMan > 0 && '남는 돈은 넣고 있는 적금을 뺀 금액이에요.'}
        </p>
      )}
      {incomes.length > 0 && (
        <details className="statement__incomes">
          <summary>
            월 수입을 찾은 입금 {incomes.filter((i) => i.included).length}건 · 뺀 입금{' '}
            {incomes.filter((i) => !i.included).length}건 보기
          </summary>
          <ul className="aside-tx__list">
            {incomes.map((i, n) => (
              <li key={n} className="statement__income" data-included={i.included}>
                <span className="aside-tx__what">
                  {shortDate(i.tx_at)} {i.payer}
                  <span className="aside-tx__reason">
                    {i.included ? '넣음' : '뺌'} · {INCOME_KINDS[i.kind]}
                  </span>
                </span>
                <span className="aside-tx__amount">{formatWon(i.amount)}</span>
              </li>
            ))}
          </ul>
          <p className="statement__note">
            사람 이름 입금은 내 다른 계좌·가족·더치페이일 수 있어 뺐어요. 실제 수입이면 월 소득 칸에
            더해 주세요.
          </p>
        </details>
      )}
    </div>
  );
}
