#!/usr/bin/env bash
# v3.8 독립 평가 — 동결 뒤 **한 번만** 돌린다. 이 결과를 보고 규칙을 고치면 이 평가셋들은 개발용으로 격하된다.
#   v4oss : 사람이 쓴 오픈소스 코드·문서에 가짜 값 (AI 자동 제작, 원문은 사람)
#   v4/D  : 편집기 화면 확대·글꼴·테마 변형 (AI 자동 제작)
#   v4/A~C: 팀원 실제 캡처가 오면 같은 방식으로 추가 (그쪽이 진짜 독립 평가)
# 구성 셋을 나란히: v3.7 / v3.8 규칙 + 기존 판별기 / v3.8 규칙 + 새 판별기(stage2_v38)
# 저장소 루트에서: bash scripts/run_v38_independent.sh
set -u
PY="$PWD/.venv/Scripts/python"
EXT="../pixelclean_external"; BASE="${BASE:-$EXT/v37_base}"
OUT="$EXT/v38_runs/independent_$(date +%m%d_%H%M).log"
SETS="${SETS:-evalset/v4oss evalset/v4/D}"
export PYTHONIOENCODING=utf-8
run() {   # $1 = 이름, $2 = 코드 폴더, $3 = 판별기(비우면 기본)
  for d in $SETS; do
    echo "=== $1 · $d"
    (cd "$2" && { [ -n "${3:-}" ] && export PIXELCLEAN_STAGE2_MODEL="$3"; true; } \
       && "$PY" -m pixelclean.eval.evalset --dir "$OLDPWD/$d" --split all --modes full 2>/dev/null | grep -E '^split|^\| (모드|full)')
  done
}
{ run "v3.7" "$BASE" ""
  run "v3.8 rules + stage2(기존)" "$PWD" ""
  [ -f models/stage2_v38.txt ] && run "v3.8 rules + stage2_v38" "$PWD" "$PWD/models/stage2_v38.txt"; } | tee "$OUT"
echo "결과: $OUT"
