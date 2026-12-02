import { useEffect, useState, type RefObject } from 'react';

/**
 * 요소 전체가 화면 높이(margin 만큼 여유를 두고) 안에 들어오는지.
 * 큰 화면 왼쪽 요약 칸을 고정할지 정한다: 넘치면 고정을 풀어 함께 스크롤되게 한다
 * (1366×768·1280×720 노트북·프로젝터에서 칸 안 스크롤바·잘림을 막는다).
 * 크기를 잴 수 없는 환경(jsdom 등)에서는 false.
 */
export function useFitsViewport(ref: RefObject<HTMLElement | null>, margin = 32): boolean {
  const [fits, setFits] = useState(false);

  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const measure = () => setFits(el.getBoundingClientRect().height + margin <= window.innerHeight);
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    window.addEventListener('resize', measure);
    return () => {
      observer.disconnect();
      window.removeEventListener('resize', measure);
    };
  }, [ref, margin]);

  return fits;
}
