import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { checkGuardrailText } from '../api/plan';
import { GuardrailTry } from './GuardrailTry';

vi.mock('../api/plan', () => ({ checkGuardrailText: vi.fn() }));
const check = vi.mocked(checkGuardrailText);

describe('GuardrailTry', () => {
  beforeEach(() => {
    check.mockReset();
  });

  it('넣은 문장을 백엔드 규칙으로 검사해 걸린 표현을 보여 준다', async () => {
    check.mockResolvedValue({
      passed: false,
      rules: [
        { rule_id: 'TEXT_FORBIDDEN', label: '오인 표현이 없는지', passed: false, found: '무조건' },
        {
          rule_id: 'TEXT_SECURITIES',
          label: '투자상품을 말하지 않는지',
          passed: true,
          found: null,
        },
        { rule_id: 'PRIVACY_PII', label: '개인정보가 없는지', passed: true, found: null },
      ],
    });
    render(<GuardrailTry />);

    await userEvent.type(screen.getByLabelText('검사할 문장'), '무조건 오르는 적금');
    await userEvent.click(screen.getByRole('button', { name: '검사하기' }));

    expect(check).toHaveBeenCalledWith('무조건 오르는 적금');
    expect(await screen.findByText(/걸림: 이 문장은/)).toBeInTheDocument();
    expect(screen.getByText(/‘무조건’/)).toBeInTheDocument();
  });

  it('비워 두고 검사하면 예시 문장으로 검사한다', async () => {
    check.mockResolvedValue({ passed: true, rules: [] });
    render(<GuardrailTry />);

    await userEvent.click(screen.getByRole('button', { name: '검사하기' }));

    expect(check).toHaveBeenCalledWith('이 적금은 무조건 원금이 보장돼요');
    expect(await screen.findByText(/통과: 이 문장은/)).toBeInTheDocument();
  });

  it('검사에 실패하면 안내한다', async () => {
    check.mockImplementation(() => Promise.reject(new Error('network')));
    render(<GuardrailTry />);

    await userEvent.click(screen.getByRole('button', { name: '검사하기' }));

    expect(await screen.findByText(/지금은 검사하지 못했어요/)).toBeInTheDocument();
  });
});
