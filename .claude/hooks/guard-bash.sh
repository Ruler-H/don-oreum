#!/usr/bin/env bash
# PreToolUse(Bash): 권한 규칙으로 잡기 어려운 위험 명령 차단
set -euo pipefail

cmd="$(jq -r '.tool_input.command // empty')"
[ -z "$cmd" ] && exit 0

block() { echo "차단: $1" >&2; exit 2; }

# .env 내용을 셸로 우회해서 읽는 경우 (.env.example 은 허용)
if grep -Eq '(cat|less|more|head|tail|grep|rg|sed|awk|bat|source|\.|cp|base64|xxd)[[:space:]].*\.env([[:space:]]|$|\.[a-z]+)' <<<"$cmd" \
   && ! grep -Eq '\.env\.(example|sample|template)' <<<"$cmd"; then
  block ".env 파일 내용은 읽을 수 없습니다."
fi
if grep -Eq '(cat|less|more|head|tail|grep|rg|sed|awk|bat|cp|base64|xxd|jq|python[0-9.]*)[[:space:]].*(credentials/[^[:space:]]|service-account[^[:space:]]*\.json|-credentials\.json|gcp-key[^[:space:]]*\.json)' <<<"$cmd"; then
  block "서비스 계정 키 등 자격증명 파일 내용은 읽을 수 없습니다."
fi
grep -Eq '(^|[;&|[:space:]])(env|printenv)([[:space:]]*$|[[:space:]]*[;&|])' <<<"$cmd" \
  && block "환경변수 전체 출력(env/printenv)은 허용되지 않습니다."

# 파괴적 명령
grep -Eq 'rm[[:space:]]+-[a-zA-Z]*r[a-zA-Z]*f?[[:space:]]+(/|~|\$HOME|\.\.?/?)([[:space:]]|$)' <<<"$cmd" \
  && block "루트/홈/프로젝트 전체 rm -rf 는 허용되지 않습니다."
grep -Eq 'git[[:space:]]+push.*(--force|-f([[:space:]]|$)|--force-with-lease)' <<<"$cmd" \
  && block "force push 는 허용되지 않습니다."
grep -Eq 'git[[:space:]]+push.*[[:space:]](origin[[:space:]]+)?main([[:space:]]|$)' <<<"$cmd" \
  && block "main 브랜치로 직접 push 할 수 없습니다. 작업 브랜치에서 PR을 여세요."
grep -Eq 'git[[:space:]]+(reset[[:space:]]+--hard|clean[[:space:]]+-[a-z]*f)' <<<"$cmd" \
  && block "작업 내용을 지우는 git 명령은 허용되지 않습니다."
grep -Eq 'git[[:space:]]+commit.*--no-verify' <<<"$cmd" \
  && block "--no-verify 로 훅을 우회할 수 없습니다."

# 전역 설치 / 원격 스크립트 실행
grep -Eq 'npm[[:space:]]+(i|install)[[:space:]].*(-g|--global)' <<<"$cmd" \
  && block "전역 npm 설치는 허용되지 않습니다."
grep -Eq '(curl|wget)[^|]*\|[[:space:]]*(ba|z)?sh' <<<"$cmd" \
  && block "원격 스크립트를 셸로 바로 실행할 수 없습니다."

exit 0
