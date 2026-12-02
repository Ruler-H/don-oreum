import { STEP_LABELS } from '../lib/steps';

// 완만한 오름 실루엣 (왼쪽 기슭 → 정상 → 오른쪽 기슭). 네 단계는 왼쪽 비탈을 오르는 길 위의 점
const WIDTH = 360;
const HEIGHT = 150;
const BASE = 138;
const SUMMIT = { x: 214, y: 34 };
// 왼쪽 비탈 곡선 (3차 베지어): 기슭에서 정상까지
const SLOPE = [{ x: 0, y: BASE }, { x: 80, y: BASE - 4 }, { x: 140, y: 52 }, SUMMIT] as const;

function onSlope(t: number) {
  const [p0, p1, p2, p3] = SLOPE;
  const u = 1 - t;
  const mix = (a: number, b: number, c: number, d: number) =>
    u * u * u * a + 3 * u * u * t * b + 3 * u * t * t * c + t * t * t * d;
  return { x: mix(p0.x, p1.x, p2.x, p3.x), y: mix(p0.y, p1.y, p2.y, p3.y) };
}

// 단계 점의 위치 (곡선 위 비율). 마지막 '이번 달 계획'이 정상
const STOPS = [0.3, 0.55, 0.78, 1].map(onSlope);
const RIDGE =
  `M0 ${BASE} C80 ${BASE - 4} 140 52 ${SUMMIT.x} ${SUMMIT.y} ` +
  `C270 44 316 ${BASE - 6} ${WIDTH} ${BASE}`;
// 오름 뒤로 겹친 낮은 오름 하나 (제주 들판처럼)
const BACK = `M150 ${BASE} C210 ${BASE - 2} 270 70 312 66 C336 72 352 100 ${WIDTH} 112 L${WIDTH} ${BASE} Z`;

/** 첫 화면: 서비스 이름 아래 오름 실루엣. 네 단계가 오름을 오르는 길 위의 점으로 보인다 */
export function OreumHero() {
  return (
    <figure className="hero">
      <svg
        className="hero__art"
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        role="img"
        aria-label={`오름을 오르는 네 단계: ${STEP_LABELS.join(', ')}`}
      >
        <path className="hero__back" d={BACK} />
        <path className="hero__hill" d={`${RIDGE} L${WIDTH} ${BASE} L0 ${BASE} Z`} />
        <path className="hero__ridge" d={RIDGE} />
        {STOPS.map((p, i) => (
          <g key={STEP_LABELS[i]} className="hero__stop">
            <circle cx={p.x} cy={p.y} r={i === STOPS.length - 1 ? 9 : 7.5} />
            <text x={p.x} y={p.y} dy="0.35em" textAnchor="middle">
              {i + 1}
            </text>
          </g>
        ))}
      </svg>
      <figcaption className="hero__steps">
        <ol>
          {STEP_LABELS.map((label, i) => (
            <li key={label}>
              <span className="hero__index num">{i + 1}</span> {label}
            </li>
          ))}
        </ol>
      </figcaption>
    </figure>
  );
}
