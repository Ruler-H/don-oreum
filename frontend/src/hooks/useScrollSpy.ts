import { useEffect, useState } from 'react';

// 화면 위에서 이 비율 지점을 지난 구획 가운데 마지막 것을 '보고 있는 구획'으로 본다
const LINE = 0.3;

/**
 * 스크롤 위치에 따라 지금 보고 있는 구획의 id (스크롤 스파이). 구획이 없거나 꺼져 있으면 null.
 * 맨 아래까지 내리면 마지막 구획 (짧은 마지막 구획이 기준선에 닿지 못해도 강조되게).
 */
export function useScrollSpy(ids: readonly string[], enabled = true): string | null {
  const [active, setActive] = useState<string | null>(null);
  const key = ids.join(',');

  useEffect(() => {
    if (!enabled) return;
    let frame = 0;
    const measure = () => {
      frame = 0;
      const sections = key
        .split(',')
        .map((id) => document.getElementById(id))
        .filter((el): el is HTMLElement => el !== null);
      if (sections.length === 0) return setActive(null);
      const bottom =
        window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 2;
      if (bottom) return setActive(sections[sections.length - 1].id);
      const line = window.innerHeight * LINE;
      const passed = sections.filter((el) => el.getBoundingClientRect().top <= line);
      setActive((passed.at(-1) ?? sections[0]).id);
    };
    const schedule = () => {
      if (!frame) frame = requestAnimationFrame(measure);
    };
    schedule(); // 처음 위치도 다음 프레임에 잰다
    window.addEventListener('scroll', schedule, { passive: true });
    window.addEventListener('resize', schedule);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener('scroll', schedule);
      window.removeEventListener('resize', schedule);
    };
  }, [key, enabled]);

  return enabled ? active : null;
}
