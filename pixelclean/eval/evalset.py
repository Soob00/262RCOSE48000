"""실제 화면 평가셋(evalset/*.png + 같은 이름 .json) E2E 평가: OCR → 탐지 → 박스를 정답 박스와 비교.

    python -m pixelclean.eval.evalset --dir evalset            # 개발용(dev) 분할만 — 평소에는 이것만 본다
    python -m pixelclean.eval.evalset --dir evalset --split test   # 잠금 테스트 분할 — 발표 직전 한 번

누출 판정은 e2e.py와 같다: 정답 박스 면적의 80% 이상이 마스킹 박스로 덮이지 않으면 그 값(span_id)은 미탐.
줄바꿈된 값은 박스 중 하나라도 새면 미탐. 집계는 MVP 5종(SECRET_TYPES)만.
"""
from __future__ import annotations

import argparse
import csv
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
    ap.add_argument("--out", type=Path, help="값별 결과 TSV: 정답 스팬마다 모드별 누출(1), 오탐 박스마다 위치, 둘 다 그 자리의 OCR 글자")
    args = ap.parse_args()
    modes = args.modes.split(",")
    # 판별기 경로는 실행 폴더 기준이라 저장소 밖에서 돌리면 모델 없이 규칙식 대체 판별로 조용히 돈다(2026-11-24 레드팀 1차 실행이 그랬다)
    from pixelclean.detect.filter import CROSS_MODEL, DEFAULT_MODEL, model_version
    ver = model_version()
    print(f"model_version={ver}")
    if "full" in modes and not CROSS_MODEL and not DEFAULT_MODEL.exists():
        raise SystemExit(f"판별기 모델 {DEFAULT_MODEL.resolve()}이 없다 — full 모드가 규칙식 대체 판별로 돈다. "
                         "저장소 루트에서 실행하거나 PIXELCLEAN_STAGE2_MODEL을 지정할 것")
    engine = load_engine("auto")

    gold_n, kind_n = Counter(), Counter()
    miss = {m: Counter() for m in modes}
    miss_kind = {m: Counter() for m in modes}
    pred_n, fp_n, zero_leak, neg_boxes = Counter(), Counter(), Counter(), Counter()
    review_n, link_gray, link_masked = Counter(), Counter(), Counter()   # 룰북 v3.8.1 D3 경고 피로 · D4 회색 표시율
    n_img = n_neg = link_n = 0
    ocr_ms = []
    out_rows = []   # --out: 미탐 원인(OCR 손실 vs 탐지 누락)과 오탐 유형을 사람이 나누는 데 쓴다
    norm = lambda s: "".join(s.split())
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
        spans, texts = defaultdict(list), {}
        for b in ann["boxes"]:
            if b["type"] in SECRET_TYPES:
                spans[(b["span_id"], b["type"])].append(tuple(b["box"]))
                texts[(b["span_id"], b["type"])] = b.get("text", "")
        ocr_at = lambda boxes: [l.text for bl in blocks for l in bl.lines if any(box_iou(l.box, g) > 0 for g in boxes)]
        n_img += 1
        n_neg += not spans
        kind = ann.get("screen_kind", "other")
        for _, typ in spans:
            gold_n[typ] += 1
            kind_n[kind] += 1
        links = defaultdict(list)   # D4 정답(라벨 전용 타입). 줄바꿈된 링크도 한 개로 센다(미탐과 같은 스팬 단위)
        for b in ann["boxes"]:
            if b["type"] == "share_link":
                links[b["span_id"]].append(tuple(b["box"]))
        link_n += len(links)
        # ocr_exact: 정답 값이 겹치는 OCR 줄들을 이은 글자 안에 그대로 있나(공백 무시). 0이면 OCR 손실 후보
        rows_here = {k: ["gold", ann["image"]["file"], k[0], k[1], texts[k], kind, " / ".join(ocr_at(bs)),
                         int(norm(texts[k]) in norm("".join(ocr_at(bs))))] for k, bs in spans.items()}
        for m in modes:
            out = spans_to_boxes(blocks, detect(blocks, mode=m, scope=args.scope), size)
            rects = [b.box for b in out if b.masked_by_default]
            review_n[m] += sum(b.reason == "needs_review" for b in out)
            gray_links = [b.box for b in out if b.reason == "share_link"]
            link_gray[m] += sum(all(box_coverage(g, gray_links) >= OVERLAP for g in bs) for bs in links.values())
            link_masked[m] += sum(any(box_iou(p, g) > 0 for p in rects for g in bs) for bs in links.values())
            leaks = 0
            for key, boxes in spans.items():
                leaked = any(box_coverage(g, rects) < OVERLAP for g in boxes)
                rows_here[key].append(int(leaked))
                if leaked:
                    miss[m][key[1]] += 1
                    miss_kind[m][kind] += 1
                    leaks += 1
            zero_leak[m] += leaks == 0
            all_gold = [g for bs in spans.values() for g in bs]
            pred_n[m] += len(rects)
            for b in out:
                if b.masked_by_default and all(box_iou(b.box, g) == 0 for g in all_gold):
                    fp_n[m] += 1
                    out_rows.append(["fp", ann["image"]["file"], "", b.type, "", kind, " / ".join(ocr_at([b.box])), "",
                                     *[int(x == m) for x in modes], f"reason={b.reason} box={[round(v) for v in b.box]}"])
            if not spans:
                neg_boxes[m] += len(rects)
        out_rows += [r + [""] for r in rows_here.values()]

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
    if (args.dir / "missing.tsv").exists():   # 자동 라벨 평가셋에만 있다. 사람이 그린 레드팀 정답에는 해당 없음
        print("주의: 정답 박스는 자동 라벨(OCR 기반)이다. missing.tsv의 값은 박스가 없어 집계에서 빠져 있다 — 미탐률이 낙관적일 수 있다.")
    if args.out:
        with args.out.open("w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh, delimiter="\t", lineterminator="\n")
            w.writerow(["kind", "file", "span", "type", "gold_text", "screen_kind", "ocr_text", "ocr_exact", *modes, "note"])
            w.writerows(out_rows)
        print(f"값별 결과: {args.out} (gold 행의 모드 칸 1 = 누출, fp 행의 모드 칸 1 = 그 모드의 오탐)")
    with Path("runs.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "dataset": f"evalset:{args.split}",
                             "images": n_img, "gold": total, "model": ver, "metrics": rows}, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
