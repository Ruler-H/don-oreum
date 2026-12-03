import type { AgentStatus } from '../lib/agents';

// 결과 자리 카드의 상태 글자 (색만으로 구분하지 않게 글자로)
const STATUS_TEXT: Record<AgentStatus, string> = {
  waiting: '기다리는 중',
  running: '분석 중',
  done: '정리하는 중',
  fallback: '기본 결과로 채우는 중',
  error: '문제가 생겼어요',
};

type Props = {
  /** 결과 구획과 같은 제목 (예: '1. 지출 점검') */
  title: string;
  /** 이 자리에 무엇이 나오는지 */
  detail: string;
  status: AgentStatus;
  /** 기다리는 이유가 따로 있으면 (예: 계획은 앞 단계가 끝나야 시작) */
  waitingNote?: string;
};

/**
 * 진행 중 결과 자리: 결과 구획과 같은 제목·자리에 빈 카드를 두고, 결과가 오면 그 자리에 바뀌어 들어간다.
 * 반짝이는 스켈레톤 애니메이션은 쓰지 않는다 (점선 테두리 + 상태 글자).
 */
export function PendingSection({ title, detail, status, waitingNote }: Props) {
  return (
    <section className="section pending" aria-busy="true" data-status={status}>
      <h2 className="section-title">{title}</h2>
      <div className="pending__box">
        <p className="pending__status">{STATUS_TEXT[status]}</p>
        <p className="pending__detail">
          {status === 'waiting' && waitingNote ? waitingNote : detail}
        </p>
      </div>
    </section>
  );
}
