import type { Leak } from '../api/types';

// 새는 돈 종류를 훑어보기 쉽게 하는 선 아이콘 (24×24, 글자색을 따른다)
const PATHS: Record<string, string> = {
  // 커피잔
  coffee:
    'M5 9h11v5a5 5 0 0 1-5 5h-1a5 5 0 0 1-5-5V9Z M16 10h1.5a2.5 2.5 0 0 1 0 5H16 M8 3v3 M11 3v3',
  // 배달 봉투
  delivery: 'M5 8h14l-1 12H6L5 8Z M9 8V6a3 3 0 0 1 6 0v2',
  // 편의점 (차양이 있는 가게)
  store: 'M4 9l1.5-5h13L20 9 M4 9h16 M5 9v11h14V9 M10 20v-6h4v6',
  // 쇼핑 (온라인 장바구니)
  cart: 'M3 4h2.5l2 11h10l2-8H7 M9 19.5a1 1 0 1 0 0.01 0 M17 19.5a1 1 0 1 0 0.01 0',
  // 구독 (돌아오는 화살표)
  repeat: 'M4 12a8 8 0 0 1 14-5.3 M18 3v4h-4 M20 12a8 8 0 0 1-14 5.3 M6 21v-4h4',
  // 비행기
  plane: 'M2 13l8-1 5-8h2l-2 8 5 1v2l-5 1 2 6h-2l-5-6-8-1v-2Z',
  // 달 (심야)
  moon: 'M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5Z',
  // 동전 (그 밖)
  coin: 'M12 3a9 9 0 1 0 0.01 0 M9 9.5h6 M9 14.5h6 M12 7v10',
};

function iconOf(leak: Leak): string {
  const sub = leak.subcategory ?? '';
  if (sub.includes('커피') || leak.category === '카페') return 'coffee';
  if (sub.includes('배달')) return 'delivery';
  if (sub.includes('편의점')) return 'store';
  if (sub.includes('항공') || leak.leak_type === 'transport') return 'plane';
  if (leak.leak_type === 'subscription') return 'repeat';
  if (sub.includes('온라인') || leak.category === '쇼핑') return 'cart';
  if (leak.leak_type === 'late_night') return 'moon';
  return 'coin';
}

export function LeakIcon({ leak }: { leak: Leak }) {
  const name = iconOf(leak);
  return (
    <svg
      className="leak-icon"
      data-icon={name}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d={PATHS[name]} />
    </svg>
  );
}
