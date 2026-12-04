import { useCountUp } from '../hooks/useCountUp';
import { formatWon } from '../lib/format';

/**
 * 금액이 올라가며 나타나는 숫자. 화면 읽기 프로그램에는 처음부터 최종 금액을 알려 준다.
 */
export function CountUpWon({ value }: { value: number }) {
  return <CountUp value={value} format={formatWon} />;
}

/** 개월 같은 정수가 올라가며 나타나는 숫자 (단위는 밖에서 붙인다) */
export function CountUpNumber({ value }: { value: number }) {
  return <CountUp value={value} format={String} />;
}

function CountUp({ value, format }: { value: number; format: (n: number) => string }) {
  const shown = useCountUp(value);
  const final = format(value);
  if (shown === value) return <>{final}</>;
  return (
    <span aria-label={final}>
      <span aria-hidden="true">{format(shown)}</span>
    </span>
  );
}
