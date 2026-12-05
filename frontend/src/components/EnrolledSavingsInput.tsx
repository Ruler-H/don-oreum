import type { EnrolledSaving } from '../api/types';
import { ENROLLABLE, thisMonth, type EnrolledEntry, type EnrolledValue } from '../lib/enrolled';

type Props = {
  value: EnrolledValue;
  onChange: (value: EnrolledValue) => void;
  /** 그 밖의 적금·저축 월 합계 (만 원) */
  other: number | undefined;
  onOther: (man: number | undefined) => void;
  /** 올린 거래 내역의 적금·저축 이체 월평균으로 미리 채웠는지 */
  otherFromStatement?: boolean;
  /** 올린 거래 내역에 이름이 보인 정책 적금 (가입 중일 수 있다고 알린다) */
  detected?: EnrolledSaving['name'][];
};

/**
 * 이미 가입한 정책 적금·청약: 다시 추천하지 않고, 매달 넣는 돈은 저축 여력에서 뺀다.
 * '목표 금액에 포함'을 고르면 목표 시점에 쌓여 있을 돈(백엔드 계산)을 목표에서 뺀다.
 */
export function EnrolledSavingsInput({
  value,
  onChange,
  other,
  onOther,
  otherFromStatement = false,
  detected = [],
}: Props) {
  const hinted = detected.filter((name) => !(name in value));
  const update = (name: EnrolledSaving['name'], patch: Partial<EnrolledEntry>) =>
    onChange({ ...value, [name]: { ...value[name], ...patch } });
  return (
    <fieldset className="enrolled">
      <legend className="spend__legend">이미 넣고 있는 적금 (선택)</legend>
      <p className="spend__hint">
        가입한 정책 적금은 다시 추천하지 않아요. 매달 넣는 돈은 저축 여력에서 빼고 계산해요. 목표
        금액에 포함하면 목표 시점에 쌓여 있을 돈만큼 새로 모을 돈이 줄어요.
      </p>
      {hinted.length > 0 && (
        <p className="spend__missing" role="status">
          올린 내역에 {hinted.join('·')} 납입이 보여요. 가입 중이면 체크해 주세요.
        </p>
      )}
      {ENROLLABLE.map((name) => {
        const checked = name in value;
        const entry = value[name] ?? {};
        return (
          <div key={name} className="enrolled__row">
            <label className="enrolled__check">
              <input
                type="checkbox"
                checked={checked}
                onChange={(e) => {
                  const next = { ...value };
                  if (e.target.checked) next[name] = {};
                  else delete next[name];
                  onChange(next);
                }}
              />
              {name}
            </label>
            {checked && (
              <div className="enrolled__fields">
                <label className="enrolled__amount">
                  <span>월 납입액 (만 원)</span>
                  <input
                    type="number"
                    inputMode="numeric"
                    min={0}
                    max={500}
                    placeholder="0"
                    value={entry.amount ?? ''}
                    onChange={(e) =>
                      update(name, {
                        amount: e.target.value === '' ? undefined : Number(e.target.value),
                      })
                    }
                  />
                </label>
                <label className="enrolled__amount">
                  <span>가입한 달</span>
                  <input
                    type="month"
                    max={thisMonth()}
                    value={entry.start ?? ''}
                    onChange={(e) => update(name, { start: e.target.value || undefined })}
                  />
                </label>
                <label className="enrolled__include">
                  <input
                    type="checkbox"
                    checked={entry.include ?? false}
                    onChange={(e) => update(name, { include: e.target.checked })}
                  />
                  목표 금액에 포함
                </label>
                {entry.include && !entry.start && (
                  <p className="spend__missing">
                    목표 시점에 쌓인 돈을 계산하려면 가입한 달이 필요해요.
                  </p>
                )}
              </div>
            )}
          </div>
        );
      })}
      <label className="enrolled__row enrolled__other">
        <span>그 밖의 적금·저축 (월 합계, 만 원)</span>
        <input
          type="number"
          inputMode="numeric"
          min={0}
          max={2000}
          placeholder="0"
          value={other ?? ''}
          onChange={(e) => onOther(e.target.value === '' ? undefined : Number(e.target.value))}
        />
      </label>
      {otherFromStatement && (
        <p className="spend__hint">
          올린 내역의 적금·저축 이체(적금이라고 고른 이체 포함) 월평균으로 채웠어요. 다르면 고쳐
          주세요.
        </p>
      )}
    </fieldset>
  );
}
