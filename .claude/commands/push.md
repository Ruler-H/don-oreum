---
description: 현재 브랜치(main 포함)를 원격에 push (작업 브랜치에서 인자 `pr` 을 주면 PR까지 생성)
argument-hint: "[pr]"
allowed-tools: Bash(git status*), Bash(git branch*), Bash(git log*), Bash(git diff*), Bash(git remote*), Bash(git fetch*), Bash(git rev-parse*), Bash(git push*), Bash(gh pr *)
---

## 현재 상태
- 브랜치: !`git branch --show-current`
- 원격: !`git remote -v | head -2`
- upstream: !`git rev-parse --abbrev-ref --symbolic-full-name @{u} 2>/dev/null || echo "(없음)"`
- 커밋 안 된 변경: !`git status --short`

## 할 일
인자: $ARGUMENTS

1. **브랜치 확인**: 현재 브랜치가 `main` 이면 main 에 직접 push 한다. 단, 4단계에서 올라갈 커밋 목록을 보여준 뒤 push 한다. `main` 에서는 6단계(PR)를 건너뛴다. `pr` 인자가 있으면 "main 은 PR 대상이라 PR 을 만들지 않음"이라고 알린다.
2. **원격 확인**: `origin` 이 없으면 멈추고 원격 주소를 묻는다.
3. **미커밋 변경**: 커밋 안 된 변경이 있어도 묻지 않고 커밋된 것만 push 한다. 남은 변경이 있다는 사실은 결과 보고에 적는다.
4. **올라갈 커밋 확인**: `git fetch origin` 후
   - upstream 이 있으면 `git log --oneline @{u}..HEAD`
   - 없으면 `git log --oneline origin/main..HEAD` (origin/main 이 없으면 `git log --oneline`)

   목록을 보여준다. 올라갈 커밋이 없으면 "push 할 커밋 없음"으로 끝낸다.
   원격이 앞서 있으면(`git log --oneline HEAD..@{u}` 가 비어 있지 않으면) push 하지 말고 상황을 알린다. rebase·force push 는 하지 않는다.
5. **push**: upstream 이 없으면 `git push -u origin <브랜치>`, 있으면 `git push`. `--force`, `--force-with-lease`, `--no-verify` 는 쓰지 않는다.
6. **PR (작업 브랜치이고 인자에 `pr` 이 있을 때만)**:
   - `gh pr view --json url 2>/dev/null` 로 이미 PR 이 있는지 확인하고, 있으면 URL만 알려준다.
   - 없으면 `gh pr create --base main --head <브랜치>` 로 만든다.
     - 제목: 커밋 메시지 규칙(`<gitmoji> <type>(<scope>): <제목>`)을 따른다. 커밋이 하나면 그 제목을 쓰고, 여러 개면 전체를 요약한다.
     - 본문(heredoc 으로 전달): `## 변경 사항`(커밋 요약 목록), `## 확인 방법`(실행한 검사·테스트, 안 했으면 "미실행"), 관련 이슈가 있으면 `Closes #번호`.
     - AI 생성 문구나 Co-Authored-By 같은 트레일러는 넣지 않는다.
7. push 한 브랜치, 커밋 수, PR URL(있으면)을 짧게 보고한다.
