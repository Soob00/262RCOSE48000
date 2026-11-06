"""실제 화면 평가셋(evalset/*.png + 같은 이름 .json) E2E 평가: OCR → 탐지 → 박스를 정답 박스와 비교.

    python -m pixelclean.eval.evalset --dir evalset            # 개발용(dev) 분할만 — 평소에는 이것만 본다
    python -m pixelclean.eval.evalset --dir evalset --split test   # 잠금 테스트 분할 — 발표 직전 한 번

누출 판정은 e2e.py와 같다: 정답 박스 면적의 80% 이상이 마스킹 박스로 덮이지 않으면 그 값(span_id)은 미탐.
줄바꿈된 값은 박스 중 하나라도 새면 미탐. 집계는 MVP 5종(SECRET_TYPES)만.
"""
from __future__ import annotations

import argparse
import json
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
from PIL import Image

from pixelclean.blocks.backmap import spans_to_boxes
from pixelclean.blocks.merge import merge_lines
from pixelclean.detect.pipeline import default_scope, detect
from pixelclean.eval.metrics import OVERLAP, box_coverage, box_iou
from pixelclean.ocr.engine import load_engine, run_ocr
from pixelclean.schema import SECRET_TYPES


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", type=Path, default=Path("evalset"))
    ap.add_argument("--split", default="dev", choices=["dev", "test", "all"])
    ap.add_argument("--modes", default="rules,rules+entropy,rules+struct,full")
    ap.add_argument("--scope", default=default_scope(), choices=["mvp", "all"],
                    help="mvp = 개발 시크릿만(기본, PIXELCLEAN_SCOPE), all = 개인정보 박스도 낸다 — 오탐 박스 수가 달라진다")
    args = ap.parse_args()
    modes = args.modes.split(",")
    engine = load_engine("auto")

    gold_n, kind_n = Counter(), Counter()
    miss = {m: Counter() for m in modes}
    miss_kind = {m: Counter() for m in modes}
    pred_n, fp_n, zero_leak, neg_boxes = Counter(), Counter(), Counter(), Counter()
    review_n, link_gray, link_masked = Counter(), Counter(), Counter()   # 룰북 v3.8.1 D3 경고 피로 · D4 회색 표시율
    n_img = n_neg = link_n = 0
    ocr_ms = []
    for js in sorted(args.dir.glob("*.json")):
        if js.name == "manifest.jsonl":
            continue
        ann = json.loads(js.read_text(encoding="utf-8"))
        if ann.get("format") != "pixelclean-annotation" or (args.split != "all" and ann.get("split") != args.split):
            continue
        img = np.asarray(Image.open(args.dir / ann["image"]["file"]).convert("RGB"))
        t0 = time.perf_counter()
        blocks = merge_lines(run_ocr(engine, img))
        ocr_ms.append((time.perf_counter() - t0) * 1e3)
        size = (img.shape[1], img.shape[0])
        spans = defaultdict(list)
        for b in ann["boxes"]:
            if b["type"] in SECRET_TYPES:
                spans[(b["span_id"], b["type"])].append(tuple(b["box"]))
        n_img += 1
        n_neg += not spans
        kind = ann.get("screen_kind", "other")
        for _, typ in spans:
            gold_n[typ] += 1
            kind_n[kind] += 1
        links = [tuple(b["box"]) for b in ann["boxes"] if b["type"] == "share_link"]   # D4 정답(라벨 전용 타입)
        link_n += len(links)
        for m in modes:
            out = spans_to_boxes(blocks, detect(blocks, mode=m, scope=args.scope), size)
            rects = [b.box for b in out if b.masked_by_default]
            review_n[m] += sum(b.reason == "needs_review" for b in out)
            gray_links = [b.box for b in out if b.reason == "share_link"]
            link_gray[m] += sum(box_coverage(g, gray_links) >= OVERLAP for g in links)
            link_masked[m] += sum(any(box_iou(p, g) > 0 for p in rects) for g in links)
            leaks = 0
            for (_, typ), boxes in spans.items():
                if any(box_coverage(g, rects) < OVERLAP for g in boxes):
                    miss[m][typ] += 1
                    miss_kind[m][kind] += 1
                    leaks += 1
            zero_leak[m] += leaks == 0
            all_gold = [g for bs in spans.values() for g in bs]
            pred_n[m] += len(rects)
            fp_n[m] += sum(all(box_iou(p, g) == 0 for g in all_gold) for p in rects)
            if not spans:
                neg_boxes[m] += len(rects)

    total = sum(gold_n.values())
    types = [t for t in SECRET_TYPES if gold_n[t]]
    kinds = sorted(kind_n)
    print(f"split={args.split} 이미지 {n_img}장 (음성 {n_neg}) 정답 값 {total}개 {dict(gold_n)}")
    print("| 모드 | 미탐률 | 무누출 이미지 | 오탐 박스 비율 | 음성 화면 박스 | " + " | ".join(types) + " | " + " | ".join(kinds) + " |")
    print("|" + " --- |" * (5 + len(types) + len(kinds)))
    rows = {}
    for m in modes:
        n_miss = sum(miss[m].values())
        rows[m] = {"miss_rate": n_miss / max(1, total), "zero_leak": zero_leak[m] / max(1, n_img),
                   "fp_box_rate": fp_n[m] / max(1, pred_n[m]), "neg_boxes": neg_boxes[m],
                   "needs_review_per_image": review_n[m] / max(1, n_img),
                   "share_link_gray": link_gray[m], "share_link_masked": link_masked[m], "share_link_gold": link_n}
        cells = [m, f"{rows[m]['miss_rate']:.1%}", f"{rows[m]['zero_leak']:.1%}", f"{rows[m]['fp_box_rate']:.1%}", str(neg_boxes[m])]
        cells += [f"{miss[m][t]}/{gold_n[t]}" for t in types] + [f"{miss_kind[m][k]}/{kind_n[k]}" for k in kinds]
        print("| " + " | ".join(cells) + " |")
    print(f"\nscope={args.scope} · 확인 필요(D3) 박스/화면: " + ", ".join(f"{m} {review_n[m] / max(1, n_img):.2f}" for m in modes))
    if link_n:
        print(f"공유 링크(D4) 정답 {link_n}개 — 회색 표시: " + ", ".join(f"{m} {link_gray[m]}" for m in modes)
              + " · 잘못 가림: " + ", ".join(f"{m} {link_masked[m]}" for m in modes))
    print(f"\nOCR ms p50={sorted(ocr_ms)[len(ocr_ms) // 2]:.0f}" if ocr_ms else "")
    print("주의: 정답 박스는 자동 라벨(OCR 기반)이다. missing.tsv의 값은 박스가 없어 집계에서 빠져 있다 — 미탐률이 낙관적일 수 있다.")
    with Path("runs.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "dataset": f"evalset:{args.split}",
                             "images": n_img, "gold": total, "metrics": rows}, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
