import { useState, type FormEvent } from 'react';
import { checkGuardrailText } from '../api/plan';
import type { TextCheckResult } from '../api/types';

const MAX_LENGTH = 300;
const EXAMPLE = '이 적금은 무조건 원금이 보장돼요';

type State =
  | { status: 'idle' }
  | { status: 'loading' }
  | { status: 'done'; text: string; result: TextCheckResult }
  | { status: 'error' };

/**
 * 가드레일 체험: 문장을 직접 넣어 가드레일 문장 규칙(오인 표현·투자상품·개인정보)이 잡는지 본다.
 * 계획 결과와는 따로인 체험이고, 검사는 백엔드 규칙 그대로 (LLM 없음).
 */
export function GuardrailTry() {
  const [text, setText] = useState('');
  const [state, setState] = useState<State>({ status: 'idle' });

  function submit(event: FormEvent) {
    event.preventDefault();
    const value = text.trim() || EXAMPLE;
    setState({ status: 'loading' });
    checkGuardrailText(value).then(
      (result) => setState({ status: 'done', text: value, result }),
      () => setState({ status: 'error' }),
    );
  }

  return (
    <div className="guard-try">
      <h3 className="subsection-title">가드레일 체험: 위험한 문장 넣어 보기</h3>
      <p className="muted guard-try__lead">
        계획 결과와는 따로인 체험이에요. 넣은 문장을 실제 가드레일 문장 규칙으로 바로 검사해요.
      </p>
      <form className="guard-try__form" onSubmit={submit}>
        <label className="visually-hidden" htmlFor="guard-try-text">
          검사할 문장
        </label>
        <input
          id="guard-try-text"
          className="guard-try__input"
          value={text}
          maxLength={MAX_LENGTH}
          placeholder={`예: ${EXAMPLE}`}
          onChange={(e) => setText(e.target.value)}
        />
        <button type="submit" className="button" disabled={state.status === 'loading'}>
          검사하기
        </button>
      </form>
      <div role="status" className="guard-try__result">
        {state.status === 'error' && <p>지금은 검사하지 못했어요. 잠시 뒤 다시 해 보세요.</p>}
        {state.status === 'done' && <TryResult text={state.text} result={state.result} />}
      </div>
    </div>
  );
}

function TryResult({ text, result }: { text: string; result: TextCheckResult }) {
  return (
    <>
      <p className="guard-try__verdict" data-passed={result.passed}>
        {result.passed
          ? '통과: 이 문장은 문장 규칙에 걸리지 않아요.'
          : '걸림: 이 문장은 결과로 내보내지 않고 고쳐 써요.'}
      </p>
      <p className="muted guard-try__text">“{text}”</p>
      <ul className="guard__list">
        {result.rules.map((r) => (
          <li key={r.rule_id} className="guard__item" data-status={r.passed ? 'pass' : 'error'}>
            <span className="guard__status">{r.passed ? '통과' : '걸림'}</span>
            <span className="guard__label">
              {r.label}
              {r.found && <strong className="guard-try__found"> · ‘{r.found}’</strong>}
            </span>
            <span />
          </li>
        ))}
      </ul>
    </>
  );
}
