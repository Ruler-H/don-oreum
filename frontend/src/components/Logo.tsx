/**
 * 돈오름 로고 심볼: 오름 위로 떠오르는 귤색 동전 (제주 해돋이 + 돈).
 * 색은 CSS 역할 토큰으로 칠한다 (.logo__*). 같은 모양의 파비콘·OG 이미지는 public/ 에 있다.
 */
export function Logo({ className }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 48 48" aria-hidden="true" focusable="false">
      <circle className="logo__coin" cx="30" cy="17" r="11" />
      <circle className="logo__ring" cx="30" cy="17" r="7" fill="none" strokeWidth="1.6" />
      <path
        className="logo__oreum"
        d="M1 43 C9 42 13 26 19 23.5 C22 22.4 26 22.4 29 23.5 C35 26 39 42 47 43 Z"
      />
    </svg>
  );
}
