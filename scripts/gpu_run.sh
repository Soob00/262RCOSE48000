#!/usr/bin/env bash
# 학교 GPU 서버(aikusrv, TITAN Xp 12GB x2)에서 Stage 1 본학습을 돌리는 절차. 저장소 루트에서 실행한다.
#
#   bash scripts/gpu_run.sh setup    # venv + 의존성 + GPU 확인 + 테스트
#   GPUS=0,1 bash scripts/gpu_run.sh train   # 두 GPU: KoELECTRA(앞 번호) / XLM-R(뒤 번호) 동시 학습 — nohup 백그라운드
#   GPUS=1   bash scripts/gpu_run.sh train   # GPU 하나(공용 서버에서 하나만 배정된 경우): KoELECTRA → XLM-R 순차
#   bash scripts/gpu_run.sh status   # 학습 진행 로그 꼬리
#   bash scripts/gpu_run.sh eval     # 홀드아웃·학습 템플릿 ablation (두 모델) — 전체 클래스 표 + MVP 5종 표 + 오탐 타입 분해
#   bash scripts/gpu_run.sh curve    # Stage 1 × Stage 2 임계값 스윕 → 미탐 ≤3% 중 오탐 최소 조합
#   bash scripts/gpu_run.sh msr      # MSR 2026 벤치마크를 Zenodo에서 저장소 밖(~/pixelclean_external)으로 내려받는다
#   GPUS=0 bash scripts/gpu_run.sh cross   # Stage 2 cross-encoder (MSR train + 합성) 학습 → models/stage2_cross
#   GPUS=1 bash scripts/gpu_run.sh stage1msr   # Stage 1을 MSR 실제 텍스트 + 합성으로 재학습 → models/koelectra_msr (오탐 대책)
#
# 규칙(CLAUDE.md): fp16 금지(코드가 자동으로 끔), GPU는 반드시 하나씩 지정, 평가 데이터는 학습에 넣지 않는다.
set -euo pipefail
cd "$(dirname "$0")/.."

PY=.venv/bin/python
TRAIN=data/synth_train_v2.jsonl
EPOCHS="${EPOCHS:-5}"
BATCH="${BATCH:-16}"
NOISE="${NOISE:-0.03}"

setup() {
  [ -d .venv ] || python3 -m venv .venv
  $PY -m pip install -U pip >/dev/null
  # 드라이버 535(CUDA 12.2)라 기본 휠(cu128+)은 GPU를 못 본다 → cu121 휠을 먼저 박고, transformers는 4.x(5.x는 torch 2.6+ 필요)
  $PY -m pip install "torch==2.5.1" --index-url https://download.pytorch.org/whl/cu121
  $PY -m pip install -e ".[train,dev]" faker
  $PY -m pip uninstall -y datasets >/dev/null 2>&1 || true   # 안 쓰는데 설치돼 있으면 Trainer import가 깨진다
  # KoELECTRA는 HF에 pytorch_model.bin만 있다. transformers 4.57+는 torch<2.6에서 .bin 로딩을 막으므로(CVE-2025-32434)
  # safetensors로 바꿔 로컬 폴더에서 읽는다. train은 이 폴더를 쓴다.
  [ -f models/koelectra-base/model.safetensors ] || $PY - <<'EOF'
import os, shutil, torch
from huggingface_hub import snapshot_download
from safetensors.torch import save_file
src = snapshot_download("monologg/koelectra-base-v3-discriminator")
dst = "models/koelectra-base"; os.makedirs(dst, exist_ok=True)
for f in ("config.json", "tokenizer_config.json", "vocab.txt"):
    shutil.copy(os.path.join(src, f), dst)
sd = torch.load(os.path.join(src, "pytorch_model.bin"), map_location="cpu", weights_only=True)
save_file({k: v.detach().clone().contiguous() for k, v in sd.items()}, os.path.join(dst, "model.safetensors"))
print("KoELECTRA → safetensors:", len(sd), "tensors →", dst)
EOF
  echo "--- GPU 확인 (기대: (6, 1) x 2, fp16=False)"
  $PY - <<'EOF'
import torch
assert torch.cuda.is_available(), "CUDA가 안 보인다. nvidia-smi와 torch 휠(cu12x) 확인"
for i in range(torch.cuda.device_count()):
    p = torch.cuda.get_device_properties(i)
    print(f"GPU{i}: {p.name} cc={torch.cuda.get_device_capability(i)} mem={p.total_memory/2**30:.1f}GB")
x = torch.randn(256, 256, device="cuda") @ torch.randn(256, 256, device="cuda")  # 커널 실제 실행 확인
from pixelclean.detect.model.train import use_fp16
print("fp16 =", use_fp16(), "(TITAN Xp에서는 False여야 한다)")
EOF
  echo "--- 테스트"
  $PY -m pytest -q
  echo "--- 학습 데이터 확인"
  [ -f "$TRAIN" ] || { echo "$TRAIN 이 없다. 로컬에서 build --text-only --split train --n 6000 --seed 1 로 만들어 가져올 것"; exit 1; }
  wc -l "$TRAIN"
  [ -f models/stage2_lgbm.txt ] || echo "경고: models/stage2_lgbm.txt 없음 — ablation의 full 행이 휴리스틱으로 돈다"
  echo "setup 완료. 다음: bash scripts/gpu_run.sh train"
}

train_one() {  # $1=GPU 번호, $2=모델 이름, $3=출력 이름
  CUDA_VISIBLE_DEVICES=$1 $PY -m pixelclean.detect.model.train --train "$TRAIN" --noise "$NOISE" \
      --epochs "$EPOCHS" --batch "$BATCH" --model "$2" --out "models/$3" > "logs/$3.log" 2>&1
}

train() {
  # setup이 실패한 채로 train을 치면 CPU에서 조용히 돌아간다(2026-10-11 실제 사고) — CUDA 없으면 시작하지 않는다
  $PY -c "import torch, sys; sys.exit(0 if torch.cuda.is_available() else 1)" \
    || { echo "CUDA가 안 보인다. 드라이버 535면 torch를 cu121 휠로: .venv/bin/pip install torch==2.5.1 --index-url https://download.pytorch.org/whl/cu121"; exit 1; }
  [ -f models/koelectra-base/model.safetensors ] || { echo "models/koelectra-base 없음 — 먼저 bash scripts/gpu_run.sh setup"; exit 1; }
  mkdir -p logs
  IFS=, read -r G0 G1 <<< "${GPUS:-0,1}"
  export -f train_one; export PY TRAIN NOISE EPOCHS BATCH
  if [ -n "${G1:-}" ]; then
    echo "KoELECTRA → GPU $G0, XLM-R → GPU $G1 동시 (epochs=$EPOCHS batch=$BATCH noise=$NOISE)"
    nohup bash -c "train_one $G0 models/koelectra-base koelectra" >/dev/null 2>&1 &
    nohup bash -c "train_one $G1 xlm-roberta-base xlmr" >/dev/null 2>&1 &
  else
    echo "GPU $G0 하나: KoELECTRA → XLM-R 순차 (epochs=$EPOCHS batch=$BATCH noise=$NOISE)"
    nohup bash -c "train_one $G0 models/koelectra-base koelectra && train_one $G0 xlm-roberta-base xlmr" \
      > logs/chain.log 2>&1 &
  fi
  echo "진행 확인: bash scripts/gpu_run.sh status   |   OOM이면 BATCH=8 GPUS=$G0 bash scripts/gpu_run.sh train"
}

status() {
  set +e +o pipefail  # grep이 아무것도 못 찾아도(학습 초반) 여기서 멈추면 안 된다 — 2026-10-11 실제 사고
  echo "학습 프로세스: $(pgrep -fc 'detect.model.train' || echo 0)개 (기대 2)"
  for m in koelectra xlmr; do
    echo "=== $m"
    if [ -f "logs/$m.log" ]; then
      grep -a "screens train" "logs/$m.log" | tail -n1
      tr '\r' '\n' < "logs/$m.log" | grep -a "/[0-9]* \[" | tail -n1   # tqdm 진행 바는 \r로 덮어쓴다
      grep -a "eval_recall" "logs/$m.log" | tail -n2
      tail -n 3 "logs/$m.log" | grep -a "Error\|Traceback" && echo "  ↑ 오류 — tail -n 30 logs/$m.log 로 확인"
    else
      echo "  로그 없음 (아직 시작 안 됨)"
    fi
  done
  nvidia-smi --query-gpu=index,memory.used,utilization.gpu --format=csv
}

eval_models() {
  # MODELS="koelectra_msr" bash scripts/gpu_run.sh eval 처럼 모델 목록을 바꿀 수 있다. models/stage2_cross가 있으면 cross 행도 찍는다
  for m in ${MODELS:-koelectra xlmr koelectra_msr}; do
    [ -f models/$m/model.safetensors ] || { echo "models/$m 없음 — 건너뜀"; continue; }
    for split in holdout train; do
      echo; echo "##### $m / --split $split  (Stage 2 = LightGBM)"
      $PY -m pixelclean.eval.ablation --n 300 --noise "$NOISE" --split $split --stage1 models/$m
      if [ -f models/stage2_cross/model.safetensors ]; then
        echo; echo "##### $m / --split $split  (Stage 2 = cross-encoder)"
        PIXELCLEAN_STAGE2_CROSS=models/stage2_cross $PY -m pixelclean.eval.ablation --n 300 --noise "$NOISE" --split $split --stage1 models/$m
      fi
    done
  done | tee logs/ablation_$(date +%m%d_%H%M).md
  echo "결과: logs/ablation_*.md — 'MVP 5종만' 표의 password·fp_rate, 홀드아웃 vs train 차이, '오탐을 찍은 타입'을 볼 것"
}

curve() {  # 미탐–오탐 곡선 (Stage 1 × Stage 2 임계값 스윕, MVP 5종 기준)
  for m in koelectra xlmr; do
    [ -f models/$m/model.safetensors ] || continue
    echo; echo "##### $m / curve holdout"
    $PY -m pixelclean.eval.curve --stage1 models/$m --n 300 --noise "$NOISE" --split holdout
  done | tee logs/curve_$(date +%m%d_%H%M).md
}

MSR_DIR="${PIXELCLEAN_MSR_DIR:-$HOME/pixelclean_external/msr2026/Secret-Leak-Detection-Issue-Report/Data}"

msr() {
  # 실제 유출 값이 들어 있는 데이터라 저장소 밖에 둔다. 개념 DOI 페이지 링크는 HTML을 주므로 최신 레코드의 API 경로로 받는다.
  local root="$HOME/pixelclean_external/msr2026"
  mkdir -p "$root"
  [ -f "$root/msr2026.zip" ] || curl -L -o "$root/msr2026.zip" \
      "https://zenodo.org/api/records/19622962/files/Secret-Leak-Detection-Issue-Report.zip/content"
  [ -f "$MSR_DIR/train.csv" ] || (cd "$root" && unzip -q -o msr2026.zip "Secret-Leak-Detection-Issue-Report/Data/*")
  ls -la "$MSR_DIR"
  echo "export PIXELCLEAN_MSR_DIR=$MSR_DIR"
}

cross() {
  [ -f "$MSR_DIR/train.csv" ] || { echo "MSR 데이터 없음 — 먼저 bash scripts/gpu_run.sh msr"; exit 1; }
  [ -f models/koelectra-base/model.safetensors ] || { echo "models/koelectra-base 없음 — 먼저 setup"; exit 1; }
  $PY -c "import torch, sys; sys.exit(0 if torch.cuda.is_available() else 1)" || { echo "CUDA가 안 보인다"; exit 1; }
  mkdir -p logs
  local g="${GPUS:-0}"; g="${g%%,*}"
  echo "cross-encoder → GPU $g (MSR train 전체 + 합성 2000화면, 2에폭)"
  PIXELCLEAN_MSR_DIR="$MSR_DIR" CUDA_VISIBLE_DEVICES=$g nohup $PY -m pixelclean.detect.filter.train_cross \
      --model models/koelectra-base --with-synth 2000 --epochs 2 --batch 32 --out models/stage2_cross \
      > logs/cross.log 2>&1 &
  echo "pid=$!  진행: tr '\\r' '\\n' < logs/cross.log | grep -a '/[0-9]* \[' | tail -n1   결과: tail -n 12 logs/cross.log"
}

stage1msr() {
  # 홀드아웃 오탐 71%의 원인은 템플릿 22개 외움. MSR 실제 이슈 텍스트(양성 4.4k + hard negative)를 Stage 1 학습에 섞는다.
  [ -f "$MSR_DIR/train.csv" ] || { echo "MSR 데이터 없음 — 먼저 bash scripts/gpu_run.sh msr"; exit 1; }
  [ -f models/koelectra-base/model.safetensors ] || { echo "models/koelectra-base 없음 — 먼저 setup"; exit 1; }
  $PY -c "import torch, sys; sys.exit(0 if torch.cuda.is_available() else 1)" || { echo "CUDA가 안 보인다"; exit 1; }
  local data="$HOME/pixelclean_external/stage1_train_msr_synth.jsonl"   # 실제 유출 값 포함 → 저장소 밖
  [ -f "$data" ] || PIXELCLEAN_MSR_DIR="$MSR_DIR" $PY -m pixelclean.data.msr_to_stage1 --synth "$TRAIN" \
      --max-negative-windows "${NEG_WINDOWS:-15000}" --out "$data"
  mkdir -p logs
  local g="${GPUS:-0}"; g="${g%%,*}"
  echo "Stage 1 (MSR + 합성) → GPU $g, epochs=${EPOCHS_MSR:-3}"
  CUDA_VISIBLE_DEVICES=$g nohup $PY -m pixelclean.detect.model.train --train "$data" --noise "$NOISE" \
      --epochs "${EPOCHS_MSR:-3}" --batch "$BATCH" --model models/koelectra-base --out models/koelectra_msr \
      > logs/koelectra_msr.log 2>&1 &
  echo "pid=$!   끝나면: $PY -m pixelclean.eval.ablation --n 300 --noise $NOISE --split holdout --stage1 models/koelectra_msr"
}

case "${1:-}" in
  setup) setup ;;
  train) train ;;
  status) status ;;
  eval) eval_models ;;
  curve) curve ;;
  msr) msr ;;
  cross) cross ;;
  stage1msr) stage1msr ;;
  *) sed -n '2,12p' "$0"; exit 1 ;;
esac
