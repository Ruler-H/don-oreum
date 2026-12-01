import { REQUIRED_LINES } from '../lib/disclaimers';

// 고지 문구. 앞의 두 줄(정보 제공용·합성 데이터)은 서버 응답과 상관없이 항상 보인다
// (예전 문구로 저장된 스냅샷을 보여 줄 때도).

// 결과가 없을 때(첫 화면) 쓰는 나머지 문구
const DEFAULT_LINES = [
  '금리는 금융감독원 공시 기준이며 가입 시점에 달라질 수 있어요.',
  '우대 금리는 조건을 채웠을 때만 적용돼요. 혜택 자격은 운영 기관에서 확인해 주세요.',
  '특정 금융상품 가입이나 투자를 권유하지 않아요.',
];

type Props = { lines?: string[] };

export function Disclaimer({ lines }: Props) {
  const rest = (lines?.length ? lines : DEFAULT_LINES).filter((l) => !REQUIRED_LINES.includes(l));
  return (
    <footer className="disclaimer">
      {REQUIRED_LINES.map((line) => (
        <p key={line} className="disclaimer__required">
          {line}
        </p>
      ))}
      {rest.map((line) => (
        <p key={line}>{line}</p>
      ))}
    </footer>
  );
}
