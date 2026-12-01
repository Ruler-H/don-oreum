import { describe, expect, it } from 'vitest';
import { formatCount, formatRate, formatShare, formatWon } from './format';

describe('formatWon (백엔드 won() 과 같은 표기)', () => {
  it.each([
    [335_000, '33만 5,000원'],
    [2_300_000, '230만 원'],
    [14_900, '1만 4,900원'],
    [900, '900원'],
    [12_345_678, '1,234만 5,678원'],
    [-50_000, '-5만 원'],
    [0, '0원'],
  ])('%d → %s', (amount, expected) => {
    expect(formatWon(amount)).toBe(expected);
  });
});

describe('기타 표기', () => {
  it('금리', () => {
    expect(formatRate(4.1)).toBe('연 4.1%');
    expect(formatRate(5)).toBe('연 5%');
  });
  it('횟수·비중', () => {
    expect(formatCount(13.7)).toBe('14회');
    expect(formatShare(0.2234)).toBe('22%');
  });
});
