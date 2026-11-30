# frontend (React)

## 스택
- React + TypeScript, Vite, npm
- 린트/포맷: ESLint + Prettier (편집 시 훅이 자동 실행)
- 테스트: Vitest + React Testing Library

## 규칙
- 함수형 컴포넌트와 훅만 사용한다. `any` 금지, 불가피하면 `unknown` 후 좁힌다.
- 컴포넌트 파일은 PascalCase(`UserCard.tsx`), 훅은 `useXxx.ts`.
- 백엔드 호출은 `src/api/`에 모아서 한다. 컴포넌트에서 `fetch`를 직접 호출하지 않는다.
- API 기본 URL은 `import.meta.env.VITE_API_BASE_URL`로 받는다. 하드코딩 금지.
- 새 컴포넌트·훅에는 테스트를 함께 작성한다 (`*.test.tsx`).

## 명령
```
npm run dev        # 개발 서버
npm run build      # 프로덕션 빌드
npm run lint       # ESLint
npm run typecheck  # tsc --noEmit
npm test           # Vitest
```
