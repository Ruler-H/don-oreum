// 가드레일이 붙인 고지 문구. 결과가 없을 때(첫 화면)는 기본 문구를 보여 준다.
const DEFAULT_LINES = [
  '금리는 금융감독원 공시 기준이며 가입 시점에 달라질 수 있어요.',
  '우대 금리는 조건을 채웠을 때만 적용돼요. 혜택 자격은 운영 기관에서 확인해 주세요.',
  '분석·비교 정보이며 특정 금융상품 가입이나 투자를 권유하지 않아요.',
];

type Props = { lines?: string[] };

export function Disclaimer({ lines }: Props) {
  return (
    <footer className="disclaimer">
      {(lines?.length ? lines : DEFAULT_LINES).map((line) => (
        <p key={line}>{line}</p>
      ))}
      <p>합성 데이터로 만든 시연용 화면이에요.</p>
    </footer>
  );
}
