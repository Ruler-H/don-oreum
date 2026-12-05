import { useRef } from 'react';

// 부스 체험용: 휴대폰으로 '내 조건으로 해 보기'를 바로 연다 (QR 은 public/booth-qr.svg, 주소 고정)
export const BOOTH_URL = 'https://don-oreum-krlw7aap5q-du.a.run.app/?mode=quick';
const SHORT_LABEL = 'don-oreum-krlw7aap5q-du.a.run.app';

/**
 * '휴대폰으로 해 보기': 큰 화면(부스 노트북)에서만 보이는 버튼 → QR 창.
 * 심사위원이 자기 휴대폰으로 조건을 넣어 직접 체험한다. 창은 브라우저 기본 dialog (Esc·닫기 버튼).
 */
export function BoothQr() {
  const dialog = useRef<HTMLDialogElement>(null);
  return (
    <>
      <button
        type="button"
        className="booth__open"
        onClick={() => dialog.current?.showModal?.()}
        aria-haspopup="dialog"
      >
        휴대폰으로 해 보기
      </button>
      <dialog ref={dialog} className="booth" aria-labelledby="booth-title">
        <h2 id="booth-title" className="booth__title">
          휴대폰으로 내 조건 넣어 보기
        </h2>
        <img
          className="booth__qr"
          src={`${import.meta.env.BASE_URL}booth-qr.svg`}
          alt="내 조건으로 해 보기로 가는 QR 코드"
          width={240}
          height={240}
        />
        <p className="booth__url num">{SHORT_LABEL}</p>
        <ol className="booth__steps">
          <li>나이·사는 곳·소득·목표만 넣어도 이번 달 계획까지 나와요.</li>
          <li>‘예시 파일 받기’로 합성 카드 내역을 받아 올리면 새는 돈까지 찾아요.</li>
          <li>넣은 값과 파일은 저장하지 않아요.</li>
        </ol>
        <form method="dialog">
          <button type="submit" className="button">
            닫기
          </button>
        </form>
      </dialog>
    </>
  );
}
