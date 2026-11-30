#!/bin/sh
# 훅에서 쓸 파이썬을 고른다: 프로젝트 .venv(Windows·macOS/Linux) → python3 → python. 인자는 그대로 넘긴다.
root=$(cd "$(dirname "$0")/.." && pwd)
for py in "$root/.venv/Scripts/python.exe" "$root/.venv/bin/python"; do
  [ -x "$py" ] && exec "$py" "$@"
done
command -v python3 >/dev/null 2>&1 && exec python3 "$@"
exec python "$@"
