import { useCallback, useEffect, useState } from 'react';

/**
 * 큰 화면 왼쪽 요약 칸의 sticky top (px).
 * - 칸이 화면 높이에 들어오면: margin (맨 위에 붙어 따라온다)
 * - 칸이 더 길면: 화면 높이 − 칸 높이 − margin (음수). 먼저 함께 스크롤되다가 칸의 아래가
 *   화면 바닥에 닿으면 그 자리에서 고정된다 → 칸 안 스크롤바·잘림 없이 늘 따라온다
 * 크기를 잴 수 없는 환경(jsdom 등)에서는 null (고정하지 않는다).
 *
 * ref 는 콜백 ref 라, 칸이 나중에 나타나도(첫 화면 → 사람 선택, 입력 → 결과) 그때부터 잰다.
 */
export function useStickyTop(margin = 16): {
  ref: (el: HTMLElement | null) => void;
  top: number | null;
} {
  const [el, setEl] = useState<HTMLElement | null>(null);
  const [top, setTop] = useState<number | null>(null);
  const ref = useCallback((node: HTMLElement | null) => setEl(node), []);

  useEffect(() => {
    if (!el || typeof ResizeObserver === 'undefined') return;
    const measure = () => {
      const height = el.getBoundingClientRect().height;
      setTop(Math.min(margin, window.innerHeight - height - margin));
    };
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    window.addEventListener('resize', measure);
    return () => {
      observer.disconnect();
      window.removeEventListener('resize', measure);
    };
  }, [el, margin]);

  return { ref, top: el ? top : null };
}
