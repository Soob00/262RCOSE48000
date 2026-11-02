#!/usr/bin/env bash
# v3.8 규칙 동결 검증 + Stage 2 재학습 (2026-11-02). 저장소 루트에서 Git Bash로: bash scripts/run_v38.sh
# 결과는 $OUT/summary.md 하나로 모인다. 판별기는 models/stage2_v38.txt로 따로 저장한다 — 기본 모델(stage2_lgbm.txt)은 덮어쓰지 않는다.
# 필요: evalset/(v1·v2·v4dev·pii_dev), ../pixelclean_external/{kdpii,msr2026,v38_tools}.
# 비교용 v3.7 코드는 ../pixelclean_external/v37_base에 git worktree로 만든다(없을 때만).
# 평가셋 test 분할과 v4/는 건드리지 않는다(동결 후 1회 측정용).
set -u
PY="$PWD/.venv/Scripts/python"
EXT="../pixelclean_external"
S="$EXT/v38_tools"                       # 보조 스크립트 (fail_cases·neg_boxes·kdpii_*)
BASE="${BASE:-$EXT/v37_base}"
[ -d "$BASE/pixelclean" ] || git worktree add --detach "$BASE" origin/ai/detector-v3.6 > /dev/null
OUT="$EXT/v38_runs/run_$(date +%m%d_%H%M)"; mkdir -p "$OUT"
export PYTHONIOENCODING=utf-8
log() { echo "[$(date +%H:%M:%S)] $*" | tee -a "$OUT/progress.log"; }

log "1/7 단위 테스트"
"$PY" -m pytest -q > "$OUT/1_pytest.log" 2>&1; tail -n 1 "$OUT/1_pytest.log" | tee -a "$OUT/progress.log"

log "2/7 개발용 세트 (v4dev·pii_dev) 실패 사례"
"$PY" "$S/fail_cases.py" "$PWD" v4dev pii_dev 2>/dev/null > "$OUT/2_devsets.log"

log "3/7 기존 dev 회귀 (v1·v2 dev, full)"
for d in evalset evalset/v2; do
  echo "=== $d" ; "$PY" -m pixelclean.eval.evalset --dir "$d" --split dev --modes full 2>/dev/null | grep -E '^split|^\| full'
done > "$OUT/3_dev_regression.log"

log "4/7 시크릿 없는 dev 화면의 박스: v3.7 vs v3.8"
{ echo "== v3.7(BASE)"; PYTHONPATH="$BASE" "$PY" "$S/neg_boxes.py" evalset evalset/v2 2>/dev/null
  echo "== v3.8"; PYTHONPATH="$PWD" "$PY" "$S/neg_boxes.py" evalset evalset/v2 2>/dev/null; } > "$OUT/4_neg_boxes.log"

log "5/7 KDPII: 개인정보 재현율(텍스트) + 대화 규칙 오탐 v3.7 vs v3.8"
{ "$PY" "$S/kdpii_eval.py" "$PWD" "$EXT/kdpii/PII_dataset_V3.json" 2>/dev/null
  echo "== chat FP v3.7(BASE)"; PYTHONPATH="$BASE" "$PY" "$S/kdpii_chat_fp.py" "$EXT/kdpii/PII_dataset_V3.json" 2>/dev/null
  echo "== chat FP v3.8"; PYTHONPATH="$PWD" "$PY" "$S/kdpii_chat_fp.py" "$EXT/kdpii/PII_dataset_V3.json" 2>/dev/null; } > "$OUT/5_kdpii.log"

log "6/7 MSR 창 파일 생성 + Stage 2 재학습 (오래 걸림)"
export PIXELCLEAN_MSR_DIR="$EXT/msr2026/Secret-Leak-Detection-Issue-Report/Data"
WIN="$EXT/msr2026/windows"
[ -f "$WIN/train.jsonl.gz" ] || "$PY" -m pixelclean.data.msr_windows --out "$WIN" > "$OUT/6a_windows.log" 2>&1
PIXELCLEAN_MSR_WINDOWS="$WIN" "$PY" -m pixelclean.detect.filter.train_v3 --msr-dir "$WIN" --out models/stage2_v38.txt \
  --num-leaves 31 --lr 0.1 --workers 6 --cache "$EXT/msr2026/stage2_v38_cache.npz" > "$OUT/6b_train.log" 2>&1
tail -n 3 "$OUT/6b_train.log" | tee -a "$OUT/progress.log"

log "7/7 새 판별기 비교: MSR test(기존 vs 새) + dev 화면(새 판별기)"
if [ -f models/stage2_v38.txt ]; then
  "$PY" -m pixelclean.eval.msr --split test --stage2 models/stage2_lgbm.txt --stage2 models/stage2_v38.txt > "$OUT/7a_msr_test.log" 2>&1
  for d in evalset evalset/v2; do
    echo "=== $d (stage2_v38)"; PIXELCLEAN_STAGE2_MODEL=models/stage2_v38.txt "$PY" -m pixelclean.eval.evalset --dir "$d" --split dev --modes full 2>/dev/null | grep -E '^split|^\| full'
  done > "$OUT/7b_dev_stage2_v38.log"
  PIXELCLEAN_STAGE2_MODEL=models/stage2_v38.txt "$PY" "$S/fail_cases.py" "$PWD" v4dev pii_dev 2>/dev/null | grep -E -- "->" > "$OUT/7c_devsets_stage2_v38.log"
fi

{ echo "# v3.8 검증 결과 ($(date '+%Y-%m-%d %H:%M'))"; for f in "$OUT"/*.log; do echo; echo "## $(basename "$f")"; echo '```'; grep -v -E "DECOY-MASKED|^  (MISS|FP) |ocr line" "$f" | tail -n 40; echo '```'; done; } > "$OUT/summary.md"
log "끝. 요약: $OUT/summary.md"
