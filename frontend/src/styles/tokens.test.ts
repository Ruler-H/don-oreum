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
const LOCAL = new Set([
  '--step',
  '--columns',
  '--height',
  '--goal',
  '--below', // 목표선을 넘는 오름에서 선 아래 몫
  '--active', // 단계 탭: 보고 있는 단계 번호 (깃발 위치)
  '--flag-height',
  '--steps-top', // 오름 단계 목록 위 여백 (깃발이 들어갈 자리)
  '--area',
  '--share',
  '--policy',
  '--compare',
  '--base',
  '--aside-top', // 큰 화면 왼쪽 요약 칸의 sticky 위치 (useStickyTop)
]);

describe('디자인 토큰', () => {
  it.each(Object.entries(sheets))('%s 는 정의된 역할 토큰만 쓴다', (_, css) => {
    const used = [...css.matchAll(/var\((--[a-z0-9-]+)\)/g)].map((m) => m[1]);
    expect(used.filter((name) => !defined.has(name) && !LOCAL.has(name))).toEqual([]);
    expect(used.filter((name) => name.startsWith('--palette-'))).toEqual([]);
  });

  it.each(Object.entries(sheets))('%s 에 직접 쓴 색이 없다', (_, css) => {
    expect(css.match(/#[0-9a-fA-F]{3,8}\b|rgba?\(/g)).toBeNull();
  });

  it('글꼴 이름이 불러오는 Pretendard 웹폰트가 등록하는 이름과 같다 (다르면 기기 기본 글꼴로 나온다)', () => {
    const imported = base.match(/@import '([^']*pretendard[^']*)'/)?.[1];
    expect(imported).toBeDefined();
    // new URL(`…${변수}`, import.meta.url) 은 Vite 가 자산 경로로 바꾸므로 경로를 먼저 만든다
    const fontPath = '../../node_modules/' + imported;
    const fontCss = read(fontPath);
    const registered = new Set([...fontCss.matchAll(/font-family:\s*'([^']+)'/g)].map((m) => m[1]));
    const first = tokens.match(/--font-sans:\s*'([^']+)'/)?.[1];
    expect(first).toBeDefined();
    expect(registered).toContain(first);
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

  it('글자·배경 조합이 명도 대비 4.5:1 을 넘는다 (WCAG AA 본문)', () => {
    const hex = (name: string): string => {
      const m = tokens.match(new RegExp(`${name}:\\s*([^;]+);`));
      if (!m) throw new Error(name);
      const value = m[1].trim();
      const ref = value.match(/^var\((--[a-z0-9-]+)\)$/);
      return ref ? hex(ref[1]) : value;
    };
    const luminance = (color: string) => {
      const [r, g, b] = [1, 3, 5].map((i) => parseInt(color.slice(i, i + 2), 16) / 255);
      const lin = (c: number) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
      return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
    };
    const contrast = (fg: string, bg: string) => {
      const [a, b] = [luminance(hex(fg)), luminance(hex(bg))].sort((x, y) => y - x);
      return (a + 0.05) / (b + 0.05);
    };
    const pairs: [string, string][] = [
      ['--color-text-muted', '--color-background'],
      ['--color-text-muted', '--color-primary-soft'],
      ['--color-text-muted', '--color-money-soft'],
      ['--color-text-muted', '--color-info-soft'],
      ['--color-text-muted', '--color-surface-sunken'],
      ['--color-money', '--color-surface'],
      ['--color-money', '--color-money-soft'],
      ['--color-money', '--color-primary-soft'],
      ['--color-info', '--color-money-soft'],
      ['--color-primary-strong', '--color-primary-soft'],
      ['--color-on-primary', '--color-primary-hover'],
      ['--color-on-primary', '--color-primary'],
      ['--color-on-primary', '--status-unmet'],
    ];
    for (const [fg, bg] of pairs) {
      expect(contrast(fg, bg), `${fg} / ${bg}`).toBeGreaterThanOrEqual(4.5);
    }
  });
});
