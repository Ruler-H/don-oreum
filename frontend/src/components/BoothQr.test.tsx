import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { BOOTH_URL, BoothQr } from './BoothQr';

describe('BoothQr', () => {
  it('버튼을 누르면 내 조건으로 해 보기 QR 창을 연다', async () => {
    // jsdom 에는 dialog.showModal 이 없어 open 만 켠다
    const showModal = vi.fn(function (this: HTMLDialogElement) {
      this.open = true;
    });
    HTMLDialogElement.prototype.showModal = showModal;
    render(<BoothQr />);

    await userEvent.click(screen.getByRole('button', { name: '휴대폰으로 해 보기' }));

    expect(showModal).toHaveBeenCalled();
    expect(screen.getByRole('img', { name: /QR 코드/ })).toHaveAttribute(
      'src',
      expect.stringMatching(/booth-qr\.svg$/),
    );
    expect(screen.getByText('don-oreum-krlw7aap5q-du.a.run.app')).toBeInTheDocument();
    expect(BOOTH_URL).toBe('https://don-oreum-krlw7aap5q-du.a.run.app/?mode=quick');
  });
});
