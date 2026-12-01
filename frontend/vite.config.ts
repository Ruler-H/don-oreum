import react from '@vitejs/plugin-react';
import { defineConfig } from 'vitest/config';

const BACKEND = 'http://localhost:8000';

export default defineConfig(({ command }) => ({
  plugins: [react()],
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
