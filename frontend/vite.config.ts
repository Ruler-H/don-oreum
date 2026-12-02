import react from '@vitejs/plugin-react';
import { defineConfig } from 'vitest/config';

const BACKEND = 'http://localhost:8000';
// 링크 공유 미리보기(og:image)는 절대 주소가 필요하다. 운영 주소를 기본으로, SITE_URL 로 바꿀 수 있다
const SITE_URL = process.env.SITE_URL ?? 'https://don-oreum-1027844336031.asia-northeast3.run.app';

export default defineConfig(({ command }) => ({
  plugins: [
    react(),
    {
      name: 'site-url',
      transformIndexHtml: (html: string) => html.replaceAll('%SITE_URL%', SITE_URL),
    },
  ],
  // 운영: Django 가 빌드 결과를 /static/ 아래로 서빙한다 (whitenoise)
  base: command === 'build' ? '/static/' : '/',
  server: {
    // 개발: 같은 출처처럼 /api·/mcp 를 Django(pdm run dev)로 넘긴다 → CORS 불필요
    proxy: { '/api': BACKEND, '/mcp': BACKEND },
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    css: false,
  },
}));
