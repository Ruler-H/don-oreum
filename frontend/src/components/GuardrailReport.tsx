import type { AmountMatch, GuardrailCheck, GuardrailIssue, GuardrailResult } from '../api/types';
import { GuardrailTry } from './GuardrailTry';

type Props = { guardrail: GuardrailResult };

const GROUPS: GuardrailCheck['group'][] = ['표현', '숫자', '근거·자격', '개인정보'];

// 색만으로 구분하지 않게 글자를 함께 쓴다
const STATUS_TEXT: Record<GuardrailCheck['status'], string> = {
  pass: '통과',
  warning: '확인 필요',
  error: '걸림',
  skipped: '건너뜀',
};

// 문제 위치(path) → 사용자에게 보이는 이름
function where(path: string): string {
  if (path.startsWith('spending.')) return '지출 분석 문장';
  if (path.startsWith('products.')) return '적금 추천 이유';
  if (path.startsWith('plan.')) return '실행 계획 문장';
  return '결과 문장';
}

/**
 * 가드레일이 결과를 내보내기 전에 무엇을 점검했는지 (규칙·대상 수·결과, 고쳐서 다시 검사한 과정).
 * 숫자는 모두 백엔드 값이다.
 */
export function GuardrailReport({ guardrail }: Props) {
  const checks = guardrail.checks ?? [];
  if (checks.length === 0) return null; // 점검 기록이 없던 예전 결과
  const byRule = new Map(checks.map((c) => [c.rule_id, c]));
  const texts = byRule.get('TEXT_FORBIDDEN')?.checked ?? 0;
  const amounts = byRule.get('TEXT_NUMBERS')?.checked ?? 0;
  const skipped = checks.some((c) => c.status === 'skipped');
  const warnings = checks.filter((c) => c.status === 'warning').length;
  const fixed = guardrail.fixed ?? [];

  return (
    <section id="guardrail" className="section guard" aria-labelledby="guardrail-title">
      <h2 id="guardrail-title" className="section-title">
        가드레일 점검 기록
      </h2>
      <p className="lead num">
        보여 드린 문장 {texts}개와 그 속 금액 {amounts}개를 규칙 {checks.length}개로 점검했어요.
        {warnings > 0 ? ` 다시 확인이 필요한 곳이 ${warnings}개 있어요.` : ' 모두 통과했어요.'}
      </p>
      {skipped && (
        <p className="guard__note">
          AI 문장 검사는 시간 안에 끝나지 않아 건너뛰고, 나머지 규칙 검사로 확인했어요.
        </p>
      )}
      {fixed.length > 0 && <FixedIssues fixed={fixed} byRule={byRule} />}
      <AmountMatches amounts={guardrail.amounts ?? []} />

      <details className="guard__more">
        <summary>규칙별 결과 보기</summary>
        {GROUPS.map((group) => {
          const items = checks.filter((c) => c.group === group);
          if (items.length === 0) return null;
          return (
            <div key={group} className="guard__group">
              <h3 className="subsection-title">{group}</h3>
              <ul className="guard__list">
                {items.map((c) => (
                  <li key={c.rule_id} className="guard__item" data-status={c.status}>
                    <span className="guard__status">{STATUS_TEXT[c.status]}</span>
                    <span className="guard__label">{c.label}</span>
                    <span className="guard__count muted num">
                      {c.checked}
                      {c.unit}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          );
        })}
      </details>
      <p className="muted guard__how">
        숫자는 모두 코드가 계산하고, AI가 쓴 문장은 내보내기 전에 이 규칙으로 점검해요. 걸리면
        고쳐서 다시 점검하고, 그래도 남으면 결과 대신 안내를 보여 드려요.
      </p>
      <GuardrailTry />
    </section>
  );
}

function FixedIssues({
  fixed,
  byRule,
}: {
  fixed: GuardrailIssue[];
  byRule: Map<string, GuardrailCheck>;
}) {
  return (
    <div className="guard__fixed">
      <p>처음 점검에서 걸린 곳을 고쳐 다시 점검하고 통과했어요.</p>
      <ul>
        {fixed.map((issue, i) => (
          <li key={i}>
            {where(issue.path)} · {byRule.get(issue.rule_id)?.label ?? issue.rule_id}
            {issue.before && issue.after && issue.before !== issue.after && (
              <span className="guard__change">
                <span>
                  고치기 전: <del>{issue.before}</del>
                </span>
                <span>
                  고친 뒤: <ins>{issue.after}</ins>
                </span>
              </span>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** 문장 속 금액마다 맞춰 본 계산값 (가드레일이 '숫자 일치'를 실제로 무엇과 대조했는지) */
function AmountMatches({ amounts }: { amounts: AmountMatch[] }) {
  if (amounts.length === 0) return null; // 예전 결과
  return (
    <details className="guard__more">
      <summary>문장 속 금액 {amounts.length}개를 맞춰 본 계산값 보기</summary>
      <ul className="guard__amounts">
        {amounts.map((a) => (
          <li key={a.amount}>
            <span className="num">{a.amount}</span>
            <span className="muted">✓ {a.source}</span>
          </li>
        ))}
      </ul>
    </details>
  );
}
