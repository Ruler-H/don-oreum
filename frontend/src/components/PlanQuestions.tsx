import { useState } from 'react';
import type { PlanQuestion } from '../api/types';

type Props = { questions: PlanQuestion[] };

/**
 * 질문 칩: 자유 대화 대신 정해진 질문만. 답은 백엔드가 결과 값으로만 만들고
 * 가드레일 문장 규칙·금액 검사를 통과한 것만 온다 (agents/questions.py). 화면은 보여 주기만 한다.
 */
export function PlanQuestions({ questions }: Props) {
  const [open, setOpen] = useState<PlanQuestion['question_id'] | null>(null);
  if (questions.length === 0) return null;
  const current = questions.find((q) => q.question_id === open);
  return (
    <section id="questions" className="section qa" aria-labelledby="qa-title">
      <h2 id="qa-title" className="section-title">
        궁금한 점 물어보기
      </h2>
      <p className="muted qa__lead">
        정해진 질문에만 답해요. 답은 위 결과의 숫자로만 만들고, 가드레일 규칙을 통과한 것만 보여
        드려요.
      </p>
      <div className="qa__chips" role="group" aria-label="질문">
        {questions.map((q) => (
          <button
            key={q.question_id}
            type="button"
            className="chips__item"
            aria-pressed={open === q.question_id}
            aria-controls="qa-answer"
            onClick={() => setOpen(open === q.question_id ? null : q.question_id)}
          >
            {q.question}
          </button>
        ))}
      </div>
      <div id="qa-answer" className="qa__answer" aria-live="polite">
        {current && (
          <>
            <p className="qa__question">{current.question}</p>
            <ul className="qa__lines num">
              {current.answer.map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
            <p className="qa__basis">근거: {current.basis}</p>
          </>
        )}
      </div>
    </section>
  );
}
