"""미탐–오탐 곡선: Stage 1 임계값 × Stage 2 임계값을 쓸어 MVP 5종 기준 recall / fp_rate 표를 만든다.

    python -m pixelclean.eval.curve --stage1 models/koelectra --n 300 --noise 0.03 --split holdout

Stage 1 추론(비싼 부분)은 화면당 한 번만 하고 decode·Stage 2만 반복한다. presets.yaml의 값을 정할 때 쓴다.
"""
from __future__ import annotations

import argparse

from pixelclean.data.augment import ocr_noise
from pixelclean.data.synth.fakes import Fakes
from pixelclean.data.synth.templates import SPLITS, make_sample
from pixelclean.detect.filter import stage2
from pixelclean.detect.model.infer import decode, load_stage1_probs
from pixelclean.detect.pipeline import merge_spans
from pixelclean.detect.rules import stage0
from pixelclean.eval.metrics import Counts
from pixelclean.schema import AUX_TYPES, SECRET_TYPES

STAGE1_THRESHOLDS = (0.35, 0.5, 0.6, 0.7, 0.8, 0.9, 0.95)
STAGE2_THRESHOLDS = (None, 0.2, 0.4, 0.6, 0.8)  # None = Stage 2 없음


def sweep(screens: list[tuple[str, list[tuple[int, int, str]]]], probs: list, use_entropy: bool = True) -> list[dict]:
    rows = []
    base = [merge_spans(stage0(t, use_entropy=use_entropy)) for t, _ in screens]  # 룰 후보는 임계값과 무관
    for t1 in STAGE1_THRESHOLDS:
        cands = [merge_spans(b + decode(t, p, t1)) for (t, _), p, b in zip(screens, probs, base)]
        for t2 in STAGE2_THRESHOLDS:
            counts = Counts()
            for (text, gold), c in zip(screens, cands):
                spans = stage2(text, c, genuine_threshold=t2) if t2 is not None else c
                counts.add([g for g in gold if g[2] in SECRET_TYPES or g[2] in AUX_TYPES],
                           [(s.start, s.end, s.type) for s in spans if s.type in SECRET_TYPES])
            s = counts.summary()
            rows.append({"stage1": t1, "stage2": t2, "recall": s["recall"], "miss": s["miss_rate"],
                         "fp_rate": s["fp_rate"], "zero_leak": s["zero_leak_rate"],
                         "password": s["per_class_recall"].get("password", float("nan")),
                         "api_key": s["per_class_recall"].get("api_key", float("nan"))})
    return rows


def table(rows: list[dict]) -> str:
    out = ["| stage1 thr | stage2 thr | recall | miss | fp_rate | zero_leak | password | api_key | 판정 |",
           "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for r in rows:
        verdict = "✅ 미탐≤3%" if r["miss"] <= 0.03 else ("△ 미탐≤10%" if r["miss"] <= 0.10 else "")
        if verdict and r["fp_rate"] <= 0.10:
            verdict += " + 오탐≤10%"
        s2 = "-" if r["stage2"] is None else f"{r['stage2']:.1f}"
        out.append(f"| {r['stage1']:.2f} | {s2} | {r['recall']:.3f} | "
                   f"{r['miss']:.3f} | {r['fp_rate']:.3f} | {r['zero_leak']:.3f} | {r['password']:.2f} | "
                   f"{r['api_key']:.2f} | {verdict} |")
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage1", required=True)
    ap.add_argument("--n", type=int, default=300)
    ap.add_argument("--noise", type=float, default=0.03)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--split", default="holdout", choices=SPLITS)
    args = ap.parse_args()

    f = Fakes(args.seed)
    samples = [make_sample(f, split=args.split) for _ in range(args.n)]
    screens = [(ocr_noise(s.text, args.noise, seed=args.seed + i) if args.noise else s.text, s.spans)
               for i, s in enumerate(samples)]
    char_probs = load_stage1_probs(args.stage1)
    probs = [char_probs(t) for t, _ in screens]
    rows = sweep(screens, probs)
    print(f"stage1={args.stage1} split={args.split} n={args.n} noise={args.noise} — MVP 5종 기준")
    print(table(rows))
    ok = [r for r in rows if r["miss"] <= 0.03]
    if ok:
        best = min(ok, key=lambda r: r["fp_rate"])
        print(f"\n미탐 ≤3% 중 오탐 최소: stage1={best['stage1']} stage2={best['stage2']} "
              f"→ recall {best['recall']:.3f}, fp {best['fp_rate']:.3f}")
    else:
        best = max(rows, key=lambda r: r["recall"])
        print(f"\n미탐 ≤3%를 만족하는 조합 없음. 최고 recall {best['recall']:.3f} (stage1={best['stage1']}, stage2={best['stage2']})")


if __name__ == "__main__":
    main()
