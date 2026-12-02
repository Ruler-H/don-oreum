/// <reference types="node" />
import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

// 테스트 설정(css: false)에서는 CSS import 가 빈 문자열이라 파일을 직접 읽는다
const read = (path: string) => readFileSync(new URL(path, import.meta.url), 'utf8');
const app = read('../App.css');
const base = read('./base.css');
const tokens = read('./tokens.css');

// 컴포넌트 CSS 는 역할 토큰만 쓴다 (tokens.css 머리말). 팔레트·hex·임의 글자 크기가 들어오면 실패
const sheets = { 'App.css': app, 'base.css': base };
const defined = new Set([...tokens.matchAll(/(--[a-z0-9-]+):/g)].map((m) => m[1]));
// 컴포넌트가 style 속성으로 넘기거나 한 구획 안에서만 쓰는 지역 변수
// (오름 단계 높이, 한 줄의 칸 수, 오름 높이 비교의 높이·목표선·그래프 높이)
const LOCAL = new Set(['--step', '--columns', '--height', '--goal', '--area', '--share', '--policy', '--compare', '--base']);

describe('디자인 토큰', () => {
  it.each(Object.entries(sheets))('%s 는 정의된 역할 토큰만 쓴다', (_, css) => {
    const used = [...css.matchAll(/var\((--[a-z0-9-]+)\)/g)].map((m) => m[1]);
    expect(used.filter((name) => !defined.has(name) && !LOCAL.has(name))).toEqual([]);
    expect(used.filter((name) => name.startsWith('--palette-'))).toEqual([]);
  });

  it.each(Object.entries(sheets))('%s 에 직접 쓴 색이 없다', (_, css) => {
    expect(css.match(/#[0-9a-fA-F]{3,8}\b|rgba?\(/g)).toBeNull();
  });

  it('글자 크기는 4단계 토큰만 쓴다', () => {
    const sizes = [...sheets['App.css'].matchAll(/font-size:\s*([^;]+);/g)].map((m) => m[1]);
    const allowed = ['display', 'title', 'body', 'caption'].map((s) => `var(--font-size-${s})`);
    expect(sizes.filter((size) => !allowed.includes(size))).toEqual([]);
  });

  it('CSS 를 실제로 읽었다', () => {
    expect(app.length).toBeGreaterThan(1000);
    expect(defined.size).toBeGreaterThan(40);
  });

  it('색 역할과 상태 색이 정의돼 있다', () => {
    for (const name of [
      '--color-primary',
      '--color-money',
      '--color-info',
      '--color-text-muted',
      '--status-met',
      '--status-check',
      '--status-unmet',
      '--shadow-raised',
    ]) {
      expect(defined.has(name), name).toBe(true);
    }
  });
});
