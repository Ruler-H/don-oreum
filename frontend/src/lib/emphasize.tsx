import type { ReactNode } from 'react';
import { CountUpNumber } from '../components/CountUp';

// 결론 문장의 핵심 숫자 (금액·개월·10년 넘게)
const KEY_NUMBER = /(\d[\d,]*(?:만(?: \d[\d,]*)?)? ?(?:원|개월)|10년 넘게)/;
const MONTHS = /^(\d+)개월$/;

/**
 * 한 줄 결론에서 핵심 숫자만 귤색으로 (글자는 그대로, 색만 바꾼다).
 * 'N개월'은 0에서 올라가며 나타난다 (값은 백엔드 계산값 그대로, 중간 값은 보여 주기용).
 */
export function emphasizeNumbers(text: string): ReactNode[] {
  return text.split(KEY_NUMBER).map((part, i) => {
    if (i % 2 === 0) return part;
    const months = MONTHS.exec(part);
    return (
      <em key={i} className="headline__num num">
        {months ? (
          <>
            <CountUpNumber value={Number(months[1])} />
            개월
          </>
        ) : (
          part
        )}
      </em>
    );
  });
}
