// 시연용 합성 페르소나 (backend synthetic_users 와 같은 사람들). 상세 정보는 API 응답으로 받는다.
export type Persona = {
  id: string;
  name: string;
  age: number;
  summary: string;
  goal: string;
  keyword: string; // 첫 화면 배지: 어떤 이야기가 나올지 미리 보여 준다
};

export const PERSONAS: Persona[] = [
  {
    id: 'u001',
    name: '하늘',
    age: 26,
    summary: '제주시 노형동 · IT 신입 개발자 · 원룸 월세 1인 가구',
    goal: '1년 안에 비상금 1,000만 원',
    keyword: '새는 돈',
  },
  {
    id: 'u002',
    name: '은별',
    age: 29,
    summary: '서귀포시 동홍동 · 호텔 교대 근무 · 행복주택 1인 가구',
    goal: '2년 뒤 전세 보증금 마련',
    keyword: '전세 보증금',
  },
  {
    id: 'u003',
    name: '바다',
    age: 24,
    summary: '제주시 아라동 · 공공기관 청년 인턴 · 부모님과 4인 가구',
    goal: '첫 적금 월 30만 원',
    keyword: '첫 적금',
  },
];

export function findPersona(id: string | null): Persona | undefined {
  return PERSONAS.find((p) => p.id === id);
}
