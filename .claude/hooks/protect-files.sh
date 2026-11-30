#!/usr/bin/env bash
# PreToolUse(Read|Edit|Write|MultiEdit): 비밀 파일 및 보호 대상 파일 접근 차단
set -euo pipefail

input="$(cat)"
tool="$(jq -r '.tool_name // empty' <<<"$input")"
path="$(jq -r '.tool_input.file_path // empty' <<<"$input")"
[ -z "$path" ] && exit 0

base="$(basename "$path")"

# 1) 비밀 파일: 읽기/쓰기 모두 차단 (.env.example 은 허용)
case "$base" in
  .env.example|.env.sample|.env.template) ;;
  .env|.env.*|*.pem|*.key|id_rsa*|*.p12)
    echo "차단: 비밀 파일($base)은 읽거나 수정할 수 없습니다. 필요한 키 이름은 .env.example 을 참고/수정하세요." >&2
    exit 2 ;;
esac

# 2) 쓰기 보호: 잠금파일·적용된 마이그레이션은 직접 편집 금지
if [ "$tool" != "Read" ]; then
  case "$path" in
    */package-lock.json|*/pdm.lock)
      echo "차단: 잠금파일($base)은 직접 편집하지 말고 npm/pdm 명령으로 갱신하세요." >&2
      exit 2 ;;
    */migrations/[0-9]*.py)
      # 이미 git에 커밋된 마이그레이션만 차단 (새로 만든 건 허용)
      if [ -f "$path" ] && git -C "$CLAUDE_PROJECT_DIR" ls-files --error-unmatch "$path" >/dev/null 2>&1; then
        echo "차단: 커밋된 마이그레이션($base)은 수정하지 말고 새 마이그레이션을 만드세요." >&2
        exit 2
      fi ;;
  esac
fi

exit 0
