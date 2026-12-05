import { useCountUp } from '../hooks/useCountUp';
import { formatWon } from '../lib/format';

/**
 * 금액이 올라가며 나타나는 숫자. 화면 읽기 프로그램에는 처음부터 최종 금액을 알려 준다.
 * 그래프·카드의 숫자에만 쓴다. 문장 속 숫자는 올라가는 동안 틀린 문장이 되니 쓰지 않는다.
 */
export function CountUpWon({ value }: { value: number }) {
  const shown = useCountUp(value);
  const final = formatWon(value);
  if (shown === value) return <>{final}</>;
  return (
    <span aria-label={final}>
      <span aria-hidden="true">{formatWon(shown)}</span>
    </span>
  );
}
