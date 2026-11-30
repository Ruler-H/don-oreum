---
description: 변경사항을 분석해 Gitmoji + Conventional 형식으로 커밋
argument-hint: "[추가 설명 또는 이슈 번호]"
allowed-tools: Bash(git status*), Bash(git diff*), Bash(git log*), Bash(git add*), Bash(git commit*), Bash(git branch*)
---

## 현재 상태
- 브랜치: !`git branch --show-current`
- 상태: !`git status --short`
- 스테이징된 변경: !`git diff --staged --stat`
- 최근 커밋: !`git log --oneline -5 2>/dev/null || echo "(커밋 없음)"`

## 할 일
루트 CLAUDE.md 의 "커밋 메시지" 규칙을 따른다. 추가 정보: $ARGUMENTS

1. 현재 브랜치(`main` 포함)에 그대로 커밋한다. 브랜치를 새로 만들지 않는다.
2. 스테이징된 변경이 없으면 변경 파일을 직접 골라 `git add <파일>` 로 올린다. 묻지 않는다. `git add -A` / `git add .` 는 쓰지 않는다. `.env`·자격증명 같은 비밀 파일은 올리지 않는다.
3. `git diff --staged` 를 읽고 변경 성격에 맞는 type·scope 를 고른다. 성격이 다른 변경이 섞여 있으면 묻지 않고 스스로 나눠 여러 커밋으로 만든다.
4. 메시지를 작성해 바로 커밋한다. 여러 줄 메시지는 heredoc 으로 전달한다:
   ```
   git commit -F - <<'EOF'
   ✨ feat(backend): 회원가입 API 추가

   - 이메일 중복 검사
   EOF
   ```
5. commit-msg 훅이 거부하면 오류 내용대로 메시지를 고쳐 다시 시도한다. `--no-verify` 는 쓰지 않는다.
6. Co-Authored-By 등 AI 트레일러는 넣지 않는다.
7. 끝나면 만든 커밋 목록과 나눈 기준을 짧게 보고한다.
