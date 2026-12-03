/**
 * 앞말의 받침에 맞춰 조사를 붙인다: withJosa('가드레일', '은') → '가드레일은'.
 * 백엔드 narration._particle 과 같은 규칙 (ㄹ 받침 뒤 '로', 숫자는 읽는 소리, 괄호 안 마지막 글자).
 * 이름이 바뀌는 자리('{이름}은(는)', '{정책 이름}과')에 조사를 고정해 두지 않으려고 쓴다.
 */
export type Josa =
  '은' | '는' | '이' | '가' | '을' | '를' | '과' | '와' | '으로' | '로' | '이에요' | '예요';

// [받침 있을 때, 받침 없을 때]
const PAIRS: Record<Josa, [string, string]> = {
  은: ['은', '는'],
  는: ['은', '는'],
  이: ['이', '가'],
  가: ['이', '가'],
  을: ['을', '를'],
  를: ['을', '를'],
  과: ['과', '와'],
  와: ['과', '와'],
  으로: ['으로', '로'],
  로: ['으로', '로'],
  이에요: ['이에요', '예요'],
  예요: ['이에요', '예요'],
};

const HANGUL_START = 0xac00;
const HANGUL_END = 0xd7a3;
const RIEUL = 8; // 종성 ㄹ
// 숫자는 읽는 소리로: 영 일 삼 육 칠 팔 → 받침
const DIGITS_WITH_BATCHIM = '013678';

export function josa(word: string, particle: Josa): string {
  const [withBatchim, without] = PAIRS[particle];
  // '적금 (월 30만 원)'처럼 괄호·따옴표로 끝나면 그 안의 마지막 글자로 읽는다
  const last = word.replace(/[\s)\]}"'’”」』]+$/u, '').slice(-1);
  const code = last.codePointAt(0) ?? 0;
  if (code >= HANGUL_START && code <= HANGUL_END) {
    const jong = (code - HANGUL_START) % 28;
    if ((particle === '으로' || particle === '로') && jong === RIEUL) return without;
    return jong ? withBatchim : without;
  }
  if (/\d/.test(last)) return DIGITS_WITH_BATCHIM.includes(last) ? withBatchim : without;
  return without;
}

export function withJosa(word: string, particle: Josa): string {
  return word + josa(word, particle);
}
