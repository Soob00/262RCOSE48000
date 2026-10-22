"""Stage 2를 MSR 2026 이슈 리포트 학습 분할(실제 텍스트·사람 라벨)로 학습한다 — 합성 전용 학습의 대안 실험.

    PIXELCLEAN_MSR_DIR=<Data 폴더> python -m pixelclean.detect.filter.train_msr --with-synth 4000 --out models/stage2_lgbm.txt

위 명령이 기본 Stage 2 모델을 만든다(2026-10-11부터). --with-synth 없이 MSR만 쓰면 우리 합성 홀드아웃에서
접속 문자열 재현율이 0.87 → 0.33으로 떨어지니 반드시 합성을 섞을 것.
라벨 매핑: MSR의 1(진짜) → genuine. 0(오탐)은 플레이스홀더 피처가 켜지면 placeholder, 아니면 irrelevant로 두어
기존 3-class 인터페이스(detect/filter/__init__.py::classify)와 호환한다. test.csv·test_wild.csv는 ROLES가 학습을 막는다.
--with-synth를 주면 합성 후보도 함께 넣는다(우리 도메인 문맥 유지).
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np

from pixelclean.data.loaders.msr import Candidate, load_split
from pixelclean.detect.filter import LABELS
from pixelclean.detect.filter.features import FEATURE_NAMES, extract
from pixelclean.detect.filter.train import build_xy, candidates

_PLACEHOLDER_IDX = (FEATURE_NAMES.index("placeholder_shape"), FEATURE_NAMES.index("placeholder_word"),
                    FEATURE_NAMES.index("value_equals_key"))


def msr_xy(cands: list[Candidate]) -> tuple[np.ndarray, np.ndarray]:
    xs, ys = [], []
    for c in cands:
        f = extract(c.text, c.start, c.end)
        if c.label == 1:
            y = 0
        else:
            y = 1 if any(f[i] for i in _PLACEHOLDER_IDX) else 2
        xs.append(f)
        ys.append(y)
    return np.array(xs, dtype=float), np.array(ys)


def main() -> None:
    import lightgbm as lgb
    from sklearn.metrics import classification_report

    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="models/stage2_msr.txt")
    ap.add_argument("--n", type=int, default=0, help="MSR 학습 후보 상한 (0=전체)")
    ap.add_argument("--with-synth", type=int, default=0, help="합성 화면 수를 추가로 섞는다 (0=안 섞음)")
    ap.add_argument("--stage1", default=None,
                    help="Stage 1 모델 디렉터리 — 합성 후보에 모델이 뿌린 후보(쓰레기 포함)도 넣어 Stage 2가 그걸 배운다")
    args = ap.parse_args()

    train, _ = load_split("train", "train", args.n)
    val, _ = load_split("val", "validate")
    x_train, y_train = msr_xy(train)
    if args.with_synth:
        stage1 = None
        if args.stage1:
            from pixelclean.detect.model.infer import load_stage1
            stage1 = load_stage1(args.stage1)
        xs, ys = build_xy(candidates(args.with_synth, seed=1, split="train", stage1=stage1))
        x_train, y_train = np.vstack([x_train, xs]), np.concatenate([y_train, ys])
    x_val, y_val = msr_xy(val)
    print(f"train={len(y_train)} (genuine={int((y_train == 0).sum())})  val={len(y_val)} (genuine={int((y_val == 0).sum())})")

    model = lgb.LGBMClassifier(objective="multiclass", n_estimators=400, learning_rate=0.05, num_leaves=31,
                               min_child_samples=20, class_weight="balanced", verbose=-1)
    model.fit(x_train, y_train, feature_name=FEATURE_NAMES)
    pred = model.predict(x_val)
    print(classification_report(y_val, pred, labels=[0, 1, 2], target_names=LABELS, digits=3, zero_division=0))
    # 우리가 실제로 쓰는 결정은 "genuine인가"의 이진 판단이다
    g_true, g_pred = y_val == 0, pred == 0
    tp = int((g_true & g_pred).sum())
    prec, rec = tp / max(1, int(g_pred.sum())), tp / max(1, int(g_true.sum()))
    print(f"val genuine-vs-rest: precision={prec:.3f} recall={rec:.3f} f1={2 * prec * rec / max(1e-9, prec + rec):.3f}")
    top = sorted(zip(model.feature_importances_, FEATURE_NAMES), reverse=True)[:8]
    print("top features:", ", ".join(f"{name}={imp}" for imp, name in top))
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    model.booster_.save_model(args.out)
    print(f"saved → {args.out}")


if __name__ == "__main__":
    main()
