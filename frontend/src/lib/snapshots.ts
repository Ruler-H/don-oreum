import { fetchSnapshot } from '../api/plan';
import type { UserPlan } from '../api/types';

// 시연 안정성: 페이지를 열 때 페르소나 스냅샷을 미리 받아 둔다.
// 서버가 실패하면 서버가 스냅샷을 보내 주지만, 부스 네트워크가 끊겨 서버에 닿지도 못하면
// 여기 받아 둔 것을 보여 준다. 새로고침해도 남도록 localStorage 에도 둔다.
const KEY = 'don-oreum:snapshot:';
const memory = new Map<string, UserPlan>();

export async function prefetchSnapshots(userIds: string[]): Promise<void> {
  await Promise.all(
    userIds.map(async (id) => {
      try {
        const plan = await fetchSnapshot(id);
        memory.set(id, plan);
        localStorage.setItem(KEY + id, JSON.stringify(plan));
      } catch {
        // 스냅샷이 없거나 받지 못해도 화면은 그대로 동작한다
      }
    }),
  );
}

export function getSnapshot(userId: string): UserPlan | null {
  const cached = memory.get(userId);
  if (cached) return cached;
  try {
    const stored = localStorage.getItem(KEY + userId);
    return stored
      ? ({ ...(JSON.parse(stored) as UserPlan), source: 'snapshot' } as UserPlan)
      : null;
  } catch {
    return null;
  }
}

/** 받아 둔 스냅샷을 지운다 (테스트용) */
export function forgetSnapshots(): void {
  memory.clear();
  for (const key of Object.keys(localStorage)) {
    if (key.startsWith(KEY)) localStorage.removeItem(key);
  }
}
