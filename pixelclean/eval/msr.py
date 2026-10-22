"""MSR 2026 이슈 리포트 벤치마크에서 후보 진위 판별 성능을 잰다 — 실제 텍스트 기준 Stage 2 정밀도.

    PIXELCLEAN_MSR_DIR=<Data 폴더> python -m pixelclean.eval.msr --split test
    PIXELCLEAN_MSR_DIR=<Data 폴더> python -m pixelclean.eval.msr --split wild --noise 0.03

후보는 이미 주어지므로(정규식이 뽑은 것) 재현율이 아니라 "주어진 후보를 진짜/오탐으로 가르는" 정밀도·재현율이다.
--noise는 본문에 OCR 혼동 노이즈를 입혀 "실제 텍스트 + OCR 열화" 조건을 흉내 낸다(길이 보존 → 오프셋 유지).
출력은 건수·비율만. 후보·본문 값은 절대 찍지 않는다.
"""
from __future__ import annotations

import argparse
from pathlib import Path

from pixelclean.config.presets import threshold
from pixelclean.data.augment import ocr_noise
from pixelclean.data.loaders.msr import Candidate, load_split
from pixelclean.detect.filter import classify
from pixelclean.detect.rules import find_gitleaks, find_structural
from pixelclean.detect.rules.entropy import shannon_entropy
from pixelclean.schema import NL, SECRET_TYPES

WINDOW = 400  # 룰은 후보 주변만 본다 — 이슈 본문은 수십만 자라 전체 스캔은 느리고, 룰은 같은 줄 문맥만 쓴다


def _window(c: Candidate) -> tuple[str, int, int]:
    a = max(0, c.start - WINDOW)
    b = min(len(c.text), c.end + WINDOW)
    return c.text[a:b], c.start - a, c.end - a


def pred_entropy(c: Candidate) -> int:
    tok = c.text[c.start:c.end]
    is_hex = all(ch in "0123456789abcdefABCDEF" for ch in tok)
    return int(shannon_entropy(tok) >= (3.0 if is_hex else 3.5))


def pred_rules(c: Candidate) -> int:
    text, s, e = _window(c)
    spans = find_gitleaks(text) + find_structural(text)
    return int(any(sp.type in SECRET_TYPES and min(sp.end, e) > max(sp.start, s) for sp in spans))


def pred_stage2(c: Candidate, model_path: Path | None, preset: str = "balanced") -> int:
    g, _, _ = classify(c.text, c.start, c.end, model_path)
    return int(g >= threshold(preset, "stage2_genuine_threshold"))


def prf(pairs: list[tuple[int, int]]) -> dict:
    tp = sum(p and g for p, g in pairs)
    fp = sum(p and not g for p, g in pairs)
    fn = sum(g and not p for p, g in pairs)
    tn = len(pairs) - tp - fp - fn
    prec = tp / max(1, tp + fp)
    rec = tp / max(1, tp + fn)
    # fpr = 오탐 / 전체 음성. wild처럼 양성이 2%뿐인 분할에서는 precision이 왜곡되므로 이것도 같이 본다
    return {"precision": prec, "recall": rec, "f1": 2 * prec * rec / max(1e-9, prec + rec),
            "fpr": fp / max(1, fp + tn), "tp": tp, "fp": fp, "fn": fn, "tn": tn}


def evaluate(cands: list[Candidate], noise: float = 0.0, seed: int = 0,
             stage2_models: dict[str, Path | None] | None = None) -> dict[str, dict]:
    if noise:
        cands = [Candidate(ocr_noise(c.text, noise, seed=seed + i), c.start, c.end, c.label, c.secret_type)
                 for i, c in enumerate(cands)]
    rows: dict[str, list[tuple[int, int]]] = {"entropy": [], "rules": []}
    models = stage2_models or {"stage2": None}
    for name in models:
        rows[name] = []
    for c in cands:
        rows["entropy"].append((pred_entropy(c), c.label))
        rows["rules"].append((pred_rules(c), c.label))
        for name, path in models.items():
            rows[name].append((pred_stage2(c, path), c.label))
    return {k: prf(v) for k, v in rows.items()}


def table(results: dict[str, dict]) -> str:
    lines = ["| method | precision | recall | F1 | FPR(neg) | TP | FP | FN | TN |",
             "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for k, r in results.items():
        lines.append(f"| {k} | {r['precision']:.3f} | {r['recall']:.3f} | {r['f1']:.3f} | {r['fpr']:.3f} | "
                     f"{r['tp']} | {r['fp']} | {r['fn']} | {r['tn']} |")
    return NL.join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="test", choices=("test", "wild", "val"))
    ap.add_argument("--n", type=int, default=0, help="앞에서 n건만 (0=전체)")
    ap.add_argument("--noise", type=float, default=0.0)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--stage2", action="append", default=None,
                    help="Stage 2 모델 파일(여러 번 가능). 없으면 기본 모델 + 홀드아웃 재학습 모델 + 휴리스틱")
    args = ap.parse_args()

    cands, unlocated = load_split(args.split, "evaluate", args.n)
    n_pos = sum(c.label for c in cands)
    print(f"split={args.split} candidates={len(cands)} positives={n_pos} unlocated={unlocated} noise={args.noise}")
    if args.stage2:
        models = {Path(p).stem: Path(p) for p in args.stage2}
    else:
        models = {"stage2_heuristic": Path("models/__no_model__"), "stage2_lgbm": Path("models/stage2_lgbm.txt"),
                  "stage2_lgbm_holdout": Path("models/stage2_lgbm_holdout.txt")}
        models = {k: v for k, v in models.items() if v.exists() or k == "stage2_heuristic"}
    print(table(evaluate(cands, args.noise, args.seed, models)))


if __name__ == "__main__":
    main()
