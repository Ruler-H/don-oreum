import type { Persona } from '../personas';

type Props = {
  personas: Persona[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  quickSelected?: boolean;
  onQuick?: () => void;
};

/** 아직 아무도 고르지 않았으면 카드, 고른 뒤에는 결과가 위로 오도록 작은 칩으로 접는다 */
export function PersonaPicker({ personas, selectedId, onSelect, quickSelected, onQuick }: Props) {
  if (selectedId || quickSelected) {
    return (
      <nav className="chips" aria-label="다른 사람 보기">
        {personas.map((p) => (
          <button
            key={p.id}
            type="button"
            className="chips__item"
            aria-pressed={p.id === selectedId}
            onClick={() => onSelect(p.id)}
          >
            {p.name} <span className="num">{p.age}세</span>
          </button>
        ))}
        {onQuick && (
          <button
            type="button"
            className="chips__item chips__item--quick"
            aria-pressed={Boolean(quickSelected)}
            onClick={onQuick}
          >
            내 조건으로 해 보기
          </button>
        )}
      </nav>
    );
  }
  return (
    <section className="personas" aria-labelledby="personas-title">
      <h2 id="personas-title" className="section-title">
        누구의 한 달을 볼까요
      </h2>
      <ul className="personas__list">
        {personas.map((p) => (
          <li key={p.id}>
            <button
              type="button"
              className="personas__item"
              aria-pressed={p.id === selectedId}
              onClick={() => onSelect(p.id)}
            >
              <span className="personas__name">
                {p.name} <span className="personas__age num">{p.age}세</span>
                <span className="badge badge--keyword">{p.keyword}</span>
              </span>
              <span className="personas__summary">{p.summary}</span>
              <span className="personas__goal">목표 · {p.goal}</span>
            </button>
          </li>
        ))}
      </ul>
      {onQuick && (
        <div className="personas__quick">
          <p className="personas__or">또는 내 조건으로</p>
          <button
            type="button"
            className="button button--block"
            aria-pressed={Boolean(quickSelected)}
            onClick={onQuick}
          >
            내 조건으로 해 보기
          </button>
          <p className="muted">나이·소득·주거·목표 몇 가지만 넣으면 혜택과 적금을 찾아요</p>
        </div>
      )}
    </section>
  );
}
