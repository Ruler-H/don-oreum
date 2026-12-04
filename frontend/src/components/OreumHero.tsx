import type { CSSProperties } from 'react';
import type { AgentStatus } from '../lib/agents';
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
// 깃발이 아직 아무 단계도 오르지 않았을 때 서 있는 기슭
const TRAILHEAD = onSlope(0.08);
const RIDGE =
  `M0 ${BASE} C80 ${BASE - 4} 140 52 ${SUMMIT.x} ${SUMMIT.y} ` +
  `C270 44 316 ${BASE - 6} ${WIDTH} ${BASE}`;
// 오름 뒤로 겹친 낮은 오름 하나 (제주 들판처럼)
const BACK = `M150 ${BASE} C210 ${BASE - 2} 270 70 312 66 C336 72 352 100 ${WIDTH} 112 L${WIDTH} ${BASE} Z`;

type Props = {
  /** 진행 화면: 단계별 상태. 주면 깃발이 끝난 단계까지 올라가고 점이 상태대로 칠해진다 */
  statuses?: AgentStatus[];
};

/**
 * 오름 실루엣. 첫 화면에서는 서비스 소개, 진행 화면에서는 단계가 끝날 때마다 깃발이 한 칸씩 오른다.
 */
export function OreumHero({ statuses }: Props) {
  const progress = statuses !== undefined;
  const reached = statuses ? countReached(statuses) : 0;
  const flag = reached === 0 ? TRAILHEAD : STOPS[reached - 1];
  const label = progress
    ? `오름 ${STEP_LABELS.length}단계 중 ${reached}단계까지 올랐어요`
    : `오름을 오르는 네 단계: ${STEP_LABELS.join(', ')}`;

  const art = (
    <svg className="hero__art" viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label={label}>
      <path className="hero__back" d={BACK} />
      <path className="hero__hill" d={`${RIDGE} L${WIDTH} ${BASE} L0 ${BASE} Z`} />
      <path className="hero__ridge" d={RIDGE} pathLength={1} />
      {STOPS.map((p, i) => (
        <g
          key={STEP_LABELS[i]}
          className="hero__stop"
          data-status={statuses?.[i] ?? 'done'}
          style={{ '--step': i } as CSSProperties}
        >
          <circle cx={p.x} cy={p.y} r={i === STOPS.length - 1 ? 9 : 7.5} />
          <text x={p.x} y={p.y} dy="0.35em" textAnchor="middle">
            {i + 1}
          </text>
          {/* 단계 이름은 점 오른쪽에 바로: 깃발은 점 위로 서니 겹치지 않고,
              점마다 높이가 달라 이름끼리도 안 겹친다 */}
          <text
            className="hero__name"
            x={p.x + (i === STOPS.length - 1 ? 14 : 12)}
            y={p.y}
            dy="0.35em"
            textAnchor="start"
          >
            {STEP_LABELS[i]}
          </text>
        </g>
      ))}
      {progress && (
        <g
          className="hero__flag"
          style={{ transform: `translate(${flag.x}px, ${flag.y - 9}px)` } as CSSProperties}
        >
          <line x1="0" y1="0" x2="0" y2="-24" />
          <path d="M0 -24 L15 -19 L0 -14 Z" />
        </g>
      )}
    </svg>
  );

  const steps = (
    // 이름은 그림 안 점 옆에 있으니, 목록은 화면 읽기·진행 상태용으로만 남긴다
    <ol className="hero__steps visually-hidden">
      {STEP_LABELS.map((stepLabel, i) => (
        <li key={stepLabel} data-status={statuses?.[i]}>
          <span className="hero__index num">{i + 1}</span>{' '}
          <span className="hero__label">{stepLabel}</span>
        </li>
      ))}
    </ol>
  );

  // 진행 화면은 단계 내비게이션 역할도 한다 (결과가 나오면 OreumSteps 가 이어받는다)
  if (progress) {
    return (
      <nav className="hero hero--progress" aria-label="오름 단계">
        {art}
        {steps}
      </nav>
    );
  }
  return (
    <figure className="hero">
      {art}
      <figcaption>{steps}</figcaption>
    </figure>
  );
}

/** 앞에서부터 연달아 끝난 단계 수 (깃발은 건너뛰지 않고 한 칸씩 오른다) */
function countReached(statuses: AgentStatus[]): number {
  const firstOpen = statuses.findIndex((s) => s !== 'done' && s !== 'fallback');
  return firstOpen === -1 ? statuses.length : firstOpen;
}
