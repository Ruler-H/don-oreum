#!/usr/bin/env bash
# PostToolUse(Edit|Write|MultiEdit): 편집된 파일 자동 포맷/린트
# 도구가 아직 설치되지 않았으면 조용히 건너뛴다. 남은 린트 오류는 Claude에게 피드백한다.
set -uo pipefail

path="$(jq -r '.tool_input.file_path // empty')"
[ -z "$path" ] || [ ! -f "$path" ] && exit 0

root="${CLAUDE_PROJECT_DIR:-$(pwd)}"
fe="$root/frontend"
be="$root/backend"

case "$path" in
  "$be"/*.py)
    cd "$be" || exit 0
    if command -v pdm >/dev/null && pdm run ruff --version >/dev/null 2>&1; then
      pdm run ruff format -q "$path" >/dev/null 2>&1
      if ! out="$(pdm run ruff check --fix -q "$path" 2>&1)"; then
        echo "ruff 린트 오류가 남아 있습니다 ($path):" >&2
        echo "$out" >&2
        exit 2
      fi
    fi ;;

  "$fe"/*.ts|"$fe"/*.tsx|"$fe"/*.js|"$fe"/*.jsx|"$fe"/*.css|"$fe"/*.json|"$fe"/*.md)
    cd "$fe" || exit 0
    [ -x node_modules/.bin/prettier ] && node_modules/.bin/prettier --write --log-level warn "$path" >/dev/null 2>&1
    case "$path" in
      *.ts|*.tsx|*.js|*.jsx)
        if [ -x node_modules/.bin/oxlint ]; then
          if ! out="$(node_modules/.bin/oxlint --fix --deny-warnings "$path" 2>&1)"; then
            echo "oxlint 오류가 남아 있습니다 ($path):" >&2
            echo "$out" >&2
            exit 2
          fi
        fi ;;
    esac ;;
esac

exit 0
