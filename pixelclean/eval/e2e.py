"""이미지 E2E 평가(합성 렌더): OCR → 블록 → 탐지 → 박스를 정답 픽셀 박스와 비교하고 지연을 잰다.

    python -m pixelclean.eval.e2e --n 50

누출 판정은 픽셀 기준이다: 정답 박스 면적의 80% 이상이 마스킹 박스로 덮이지 않으면 미탐.
이 수치는 합성 인도메인이며 KPI가 아니다 — KPI는 자체 평가셋 500장(그 전에 미니 50장)에서 낸다.
"""
from __future__ import annotations

import argparse
import time
from collections import Counter

from pixelclean.blocks.backmap import spans_to_boxes
from pixelclean.data.synth.build import generate
from pixelclean.data.synth.templates import SPLITS
from pixelclean.detect.pipeline import detect
from pixelclean.eval.metrics import OVERLAP, box_coverage, box_iou, percentile
from pixelclean.ocr.engine import load_engine
from pixelclean.schema import AUX_TYPES, PII_TYPES, SECRET_TYPES


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=50)
    ap.add_argument("--seed", type=int, default=12345)
    ap.add_argument("--ocr", default="auto")
    ap.add_argument("--modes", default="rules,rules+entropy,full")
    ap.add_argument("--split", default="holdout", choices=SPLITS, help="holdout=처음 보는 템플릿")
    args = ap.parse_args()
    modes = args.modes.split(",")

    gold_n, miss = Counter(), {m: Counter() for m in modes}
    pred_n, fp_n, zero_leak = Counter(), Counter(), Counter()
    ious: dict[str, list[float]] = {m: [] for m in modes}
    ocr_ms, detect_ms, lost, n_images, sizes = [], {m: [] for m in modes}, 0, 0, []

    for item in generate(args.n, args.seed, load_engine(args.ocr), split=args.split):
        n_images += 1
        ocr_ms.append(item.ocr_ms)
        lost += item.lost
        sizes.append(item.meta["size"])
        gold = [g for g in item.gt_boxes if g["type"] not in AUX_TYPES]
        for g in gold:
            gold_n[g["type"]] += 1
        size = tuple(item.meta["size"])
        for mode in modes:
            t0 = time.perf_counter()
            spans = detect(item.blocks, mode=mode, scope="all")   # 합성 화면의 정답에 개인정보가 있다 — 기본 범위(mvp)면 전부 미탐으로 센다
            boxes = [b for b in spans_to_boxes(item.blocks, spans, size) if b.masked_by_default]
            detect_ms[mode].append((time.perf_counter() - t0) * 1e3)
            rects = [b.box for b in boxes]
            leaks = 0
            for g in gold:
                gb = tuple(g["box"])
                ious[mode].append(max((box_iou(gb, p) for p in rects), default=0.0))
                if box_coverage(gb, rects) < OVERLAP:
                    miss[mode][g["type"]] += 1
                    leaks += 1
            zero_leak[mode] += leaks == 0
            pred_n[mode] += len(rects)
            fp_n[mode] += sum(all(box_iou(p, tuple(g["box"])) == 0 for g in gold) for p in rects)

    total = sum(gold_n.values())
    classes = [c for c in SECRET_TYPES + PII_TYPES if gold_n[c]]
    print(f"images={n_images} gold_boxes={total} spans_lost_in_ocr={lost}")
    print("| mode | recall(px) | fp_rate | zero_leak | IoU≥0.3 | " + " | ".join(classes) + " |")
    print("|" + " --- |" * (5 + len(classes)))
    for m in modes:
        n_miss = sum(miss[m].values())
        cells = [m, f"{1 - n_miss / max(1, total):.3f}", f"{fp_n[m] / max(1, pred_n[m]):.3f}",
                 f"{zero_leak[m] / n_images:.3f}", f"{sum(i >= 0.3 for i in ious[m]) / max(1, len(ious[m])):.3f}"]
        cells += [f"{1 - miss[m][c] / gold_n[c]:.2f}" for c in classes]
        print("| " + " | ".join(cells) + " |")
    print(f"\nOCR ms      p50={percentile(ocr_ms, .5):.0f} p95={percentile(ocr_ms, .95):.0f}")
    for m in modes:
        print(f"detect ms [{m}] p50={percentile(detect_ms[m], .5):.1f} p95={percentile(detect_ms[m], .95):.1f}")
    mp = sorted(w * h / 1e6 for w, h in sizes)
    print(f"image megapixels p50={percentile(mp, .5):.2f} max={mp[-1]:.2f}")


if __name__ == "__main__":
    main()
