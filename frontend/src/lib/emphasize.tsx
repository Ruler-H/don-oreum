import type { ReactNode } from 'react';

// 결론 문장의 핵심 숫자 (금액·개월·10년 넘게)
const KEY_NUMBER = /(\d[\d,]*(?:만(?: \d[\d,]*)?)? ?(?:원|개월)|10년 넘게)/;

/**
 * 한 줄 결론에서 핵심 숫자만 귤색으로 (글자는 그대로, 색만 바꾼다).
 * 문장 속 숫자는 카운트업하지 않는다: 0부터 올라가면 잠깐 틀린 문장이 된다 ("0개월이면 모여요", 12/5).
 * 카운트업은 그래프·카드의 숫자에만 (CountUpWon).
 */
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
