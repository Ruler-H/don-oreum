import { useEffect, useState } from 'react';
import { simulateWhatIf } from '../api/plan';
import type { WhatIfBase, WhatIfResult } from '../api/types';

/** 슬라이더 값. null 은 계획 그대로 (적금액 null 은 '계획 적금액 + 더 줄인 돈', 백엔드가 정한다) */
export type WhatIfParams = { cut: number | null; deposit: number | null; loan: number | null };

export const PLAN_PARAMS: WhatIfParams = { cut: null, deposit: null, loan: null };
// 슬라이더를 끄는 동안 요청을 몰아 보내지 않게 (마지막 값만)
export const DEBOUNCE_MS = 150;

type Answer = { params: WhatIfParams; result: WhatIfResult | null; failed: boolean };

/**
 * '만약에' 시뮬레이터 상태. 계산은 백엔드(POST /api/what-if)가 하고 화면은 슬라이더 값만 보낸다
 * (숫자는 백엔드 계산값만 쓴다는 규칙). 계획 값 그대로면 요청하지 않는다.
 */
export function useWhatIf(base: WhatIfBase | null | undefined) {
  const [params, setParams] = useState<WhatIfParams>(PLAN_PARAMS);
  const [answer, setAnswer] = useState<Answer>({
    params: PLAN_PARAMS,
    result: null,
    failed: false,
  });
  const touched = params !== PLAN_PARAMS;

  useEffect(() => {
    if (!base || !touched) return;
    const controller = new AbortController();
    const timer = setTimeout(() => {
      simulateWhatIf(
        {
          base,
          cut_percent: params.cut,
          monthly_deposit: params.deposit,
          loan_ratio: params.loan,
        },
        controller.signal,
      )
        .then((result) => setAnswer({ params, result, failed: false }))
        .catch(() => {
          if (!controller.signal.aborted) setAnswer((a) => ({ ...a, params, failed: true }));
        });
    }, DEBOUNCE_MS);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [base, touched, params]);

  return {
    params,
    touched,
    /** 슬라이더를 움직인 뒤의 계산 결과 (계획 그대로면 null). 새 값 계산 중에는 이전 결과 */
    result: touched ? answer.result : null,
    pending: touched && answer.params !== params,
    failed: touched && answer.params === params && answer.failed,
    // 줄이는 비율을 바꾸면 적금액은 다시 자동으로 (더 줄인 돈이 적금에 들어가게)
    setCut: (cut: number) => setParams((p) => ({ ...p, cut, deposit: null })),
    setDeposit: (deposit: number) => setParams((p) => ({ ...p, deposit })),
    setLoan: (loan: number) => setParams((p) => ({ ...p, loan })),
    reset: () => setParams(PLAN_PARAMS),
  };
}

export type WhatIf = ReturnType<typeof useWhatIf>;
