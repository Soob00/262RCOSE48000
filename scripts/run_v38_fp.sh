#!/usr/bin/env bash
# v3.8 오탐 회귀·과적합 점검: 시크릿 없는 실제 텍스트(설치된 패키지 코드·문서)에서 v3.7 vs v3.8 마스킹 수 비교.
# run_v38.sh가 끝난 뒤(같이 돌리면 CPU를 나눠 둘 다 느려진다) 저장소 루트에서: bash scripts/run_v38_fp.sh
set -u
PY="$PWD/.venv/Scripts/python"
EXT="../pixelclean_external"
S="$EXT/v38_tools"; BASE="${BASE:-$EXT/v37_base}"
OUT="$EXT/v38_runs/fp_$(date +%m%d_%H%M).log"
export PYTHONIOENCODING=utf-8
{ echo "== v3.7(BASE)"; PYTHONPATH="$BASE" "$PY" "$S/clean_corpus_fp.py" .venv/Lib/site-packages 20000 2>/dev/null
  echo "== v3.8"; PYTHONPATH="$PWD" "$PY" "$S/clean_corpus_fp.py" .venv/Lib/site-packages 20000 2>/dev/null; } > "$OUT"
echo "결과: $OUT"; cat "$OUT"
