import type { Persona } from '../personas';

type Props = {
  personas: Persona[];
  selectedId: string | null;
  onSelect: (id: string) => void;
};

export function PersonaPicker({ personas, selectedId, onSelect }: Props) {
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
      </ul>
    </section>
  );
}
