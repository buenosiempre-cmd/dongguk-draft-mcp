#!/bin/bash
set -eu
cd "$(dirname "$0")"
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH"
for c in python3.12 python3.13 python3.11 python3; do
 if command -v "$c" >/dev/null && "$c" -c 'import sys; exit(sys.version_info<(3,11))'; then
   "$c" install.py "$@"
   exit
 fi
done
if command -v uv >/dev/null; then
  uv run --no-project --python 3.12 install.py "$@"
else
  printf 'Python 3.11 이상 또는 uv가 필요합니다. README.md를 참고하세요.\n'
  exit 1
fi
