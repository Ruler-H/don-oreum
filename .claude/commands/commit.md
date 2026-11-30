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

1. 현재 브랜치가 `main` 이면 커밋하지 말고 작업 브랜치(`feat/…`, `fix/…`)를 만들지 물어본다.
2. 스테이징된 변경이 없으면 `git status` 를 보여주고 어떤 파일을 올릴지 물어본다. `git add -A` / `git add .` 는 쓰지 않고 파일을 지정해 올린다.
3. `git diff --staged` 를 읽고 변경 성격에 맞는 type·scope 를 고른다. 성격이 다른 변경이 섞여 있으면 커밋을 나누자고 제안한다.
4. 메시지를 작성해 보여준 뒤 커밋한다. 여러 줄 메시지는 heredoc 으로 전달한다:
   ```
   git commit -F - <<'EOF'
   ✨ feat(backend): 회원가입 API 추가

   - 이메일 중복 검사
   EOF
   ```
5. commit-msg 훅이 거부하면 오류 내용대로 메시지를 고쳐 다시 시도한다. `--no-verify` 는 쓰지 않는다.
6. Co-Authored-By 등 AI 트레일러는 넣지 않는다.
