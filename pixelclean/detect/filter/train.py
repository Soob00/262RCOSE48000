"""Stage 2 LightGBM 3-class 학습 — 합성 후보만 (ablation의 "합성 전용" 비교군).

    python -m pixelclean.detect.filter.train --n 4000 --out models/stage2_synth_only.txt

기본 모델(models/stage2_lgbm.txt)은 2026-10-11부터 train_msr.py(MSR 실제 텍스트 + 합성)가 만든다 — 합성 전용 모델은
실제 텍스트에서 오탐률 70%였다(docs/HANDOFF.md §4). 이 스크립트의 --out을 기본 모델 경로로 주지 말 것.
SecretBench·FPSecretBench가 승인되면 candidates()와 같은 (text, start, end, label) 튜플로 넣어 주면 된다.
"""
from __future__ import annotations

import argparse
from pathlib import Path
from typing import Iterator

import numpy as np

from pixelclean.data.augment import ocr_noise
from pixelclean.data.synth.fakes import Fakes
from pixelclean.data.synth.templates import make_sample
from pixelclean.detect.filter import LABELS
from pixelclean.detect.filter.features import FEATURE_NAMES, extract
from pixelclean.detect.rules import stage0
from pixelclean.schema import SECRET_TYPES

Candidate = tuple[str, int, int, int]  # text, start, end, label index


def _label(span_type: str | None) -> int:
    if span_type == "placeholder":
        return 1
    return 0 if span_type in SECRET_TYPES else 2


def candidates(n_samples: int, seed: int, noise: float = 0.02, split: str = "train",
               stage1=None, use_struct: bool = True) -> Iterator[Candidate]:
    """합성 화면에서 (a) 정답 SECRET·보조 스팬 자체와 (b) **파이프라인이 실제로 올리는 후보**를 모은다.

    (b)는 Stage 0(룰+엔트로피+구조 후보)과 Stage 1(stage1을 주면) 출력을 merge_spans로 합친 것 — Stage 2가 실전에서 보게 될
    분포와 같아야 한다. 2026-10-11 전까지는 룰·엔트로피 후보만 보고 배워서 Stage 1이 뿌린 쓰레기와 구조 후보를 처음 봤다.
    """
    from pixelclean.detect.pipeline import merge_spans

    f = Fakes(seed)
    for i in range(n_samples):
        s = make_sample(f, split=split)
        text = ocr_noise(s.text, noise, seed=seed + i)  # 길이 보존 치환이라 오프셋이 유지된다
        for start, end, typ in s.spans:
            if typ in SECRET_TYPES or typ in ("placeholder", "hash_or_id"):
                yield text, start, end, _label(typ)
        spans = stage0(text, use_entropy=True, use_struct=use_struct)
        if stage1 is not None:
            spans += stage1([text])[0]
        for sp in merge_spans(spans):
            if sp.type not in SECRET_TYPES and sp.type != "hash_or_id":
                continue
            gold = next((t for a, b, t in s.spans if min(b, sp.end) > max(a, sp.start)), None)
            yield text, sp.start, sp.end, _label(gold)


def build_xy(cands: Iterator[Candidate]) -> tuple[np.ndarray, np.ndarray]:
    rows = [(extract(t, a, b), y) for t, a, b, y in cands]
    return np.array([r[0] for r in rows], dtype=float), np.array([r[1] for r in rows])


def main() -> None:
    import lightgbm as lgb
    from sklearn.metrics import classification_report

    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=4000)
    ap.add_argument("--out", default="models/stage2_synth_only.txt")
    ap.add_argument("--stage1", default=None, help="Stage 1 모델 디렉터리 — 주면 모델이 뿌린 후보도 학습에 들어간다")
    args = ap.parse_args()

    stage1 = None
    if args.stage1:
        from pixelclean.detect.model.infer import load_stage1
        stage1 = load_stage1(args.stage1)
    x_train, y_train = build_xy(candidates(args.n, seed=1, split="train", stage1=stage1))
    x_test, y_test = build_xy(candidates(args.n // 5, seed=999_983, split="holdout"))  # 처음 보는 템플릿
    model = lgb.LGBMClassifier(objective="multiclass", n_estimators=200, learning_rate=0.05, num_leaves=15,
                               min_child_samples=20, class_weight="balanced", verbose=-1)
    model.fit(x_train, y_train, feature_name=FEATURE_NAMES)
    print(classification_report(y_test, model.predict(x_test), target_names=LABELS, digits=3))
    top = sorted(zip(model.feature_importances_, FEATURE_NAMES), reverse=True)[:8]
    print("top features:", ", ".join(f"{name}={imp}" for imp, name in top))
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    model.booster_.save_model(args.out)
    print(f"saved → {args.out}  (train={len(y_train)}, test={len(y_test)})")


if __name__ == "__main__":
    main()
