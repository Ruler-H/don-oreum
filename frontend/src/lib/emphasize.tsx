import type { ReactNode } from 'react';

// 결론 문장의 핵심 숫자 (금액·개월·10년 넘게)
const KEY_NUMBER = /(\d[\d,]*(?:만(?: \d[\d,]*)?)? ?(?:원|개월)|10년 넘게)/;

/** 한 줄 결론에서 핵심 숫자만 귤색으로 (글자는 그대로, 색만 바꾼다) */
export function emphasizeNumbers(text: string): ReactNode[] {
  return text.split(KEY_NUMBER).map((part, i) =>
    i % 2 === 1 ? (
      <em key={i} className="headline__num num">
        {part}
      </em>
    ) : (
      part
    ),
  );
}
