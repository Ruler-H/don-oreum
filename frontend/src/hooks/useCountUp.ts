import { useEffect, useState } from 'react';

const DURATION_MS = 900;

/** 움직임을 보여도 되는지 (동작 줄이기 설정이거나 matchMedia 가 없으면 바로 최종 값) */
function canAnimate(): boolean {
  return (
    typeof window !== 'undefined' &&
    typeof window.matchMedia === 'function' &&
    typeof window.requestAnimationFrame === 'function' &&
    !window.matchMedia('(prefers-reduced-motion: reduce)').matches
  );
}

/**
 * 숫자가 0에서 목표 값까지 올라가는 값 (화면 연출만, 끝나면 정확히 target).
 * 값 자체는 백엔드 계산값이고 중간 값은 보여 주기용이다.
 */
export function useCountUp(target: number, duration = DURATION_MS): number {
  const animate = canAnimate();
  const [value, setValue] = useState(0);

  useEffect(() => {
    if (!animate) return;
    let frame = 0;
    const start = performance.now();
    const tick = (now: number) => {
      const t = Math.min(1, (now - start) / duration);
      const eased = 1 - (1 - t) ** 3; // 끝에서 천천히
      setValue(t === 1 ? target : Math.round(target * eased));
      if (t < 1) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [animate, target, duration]);

  return animate ? value : target;
}
