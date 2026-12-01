import type { Persona } from '../personas';

type Props = {
  personas: Persona[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  quickSelected?: boolean;
  onQuick?: () => void;
};

export function PersonaPicker({ personas, selectedId, onSelect, quickSelected, onQuick }: Props) {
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
              </span>
              <span className="personas__summary">{p.summary}</span>
              <span className="personas__goal">목표 · {p.goal}</span>
            </button>
          </li>
        ))}
        {onQuick && (
          <li>
            <button
              type="button"
              className="personas__item personas__item--quick"
              aria-pressed={Boolean(quickSelected)}
              onClick={onQuick}
            >
              <span className="personas__name">내 조건으로 해 보기</span>
              <span className="personas__summary">
                나이·소득·주거·목표 몇 가지만 넣으면 혜택과 적금을 찾아요
              </span>
            </button>
          </li>
        )}
      </ul>
    </section>
  );
}
