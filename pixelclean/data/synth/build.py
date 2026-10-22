"""합성 생성기 v2: 텍스트 템플릿 → HTML 렌더 → 열화 → 실제 OCR → 라벨 정렬 → 학습용 JSONL.

    python -m pixelclean.data.synth.build --n 5000 --out data/synth_v1.jsonl

레코드: {"kind", "blocks": [{"text", "spans": [[start, end, type]]}], "meta"} — 블록 text의 라인 경계는 "\\n"([NL]).
"""
from __future__ import annotations

import argparse
import json
import random
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

import numpy as np

from pixelclean.blocks.merge import merge_lines
from pixelclean.data.synth.align import blocks_text, split_by_block, transfer_spans
from pixelclean.data.synth.fakes import Fakes
from pixelclean.data.synth.html import to_html
from pixelclean.data.synth.render import browser, degrade, render
from pixelclean.data.synth.templates import SPLITS, Sample, make_sample
from pixelclean.ocr.engine import OcrEngine, load_engine, run_ocr
from pixelclean.schema import Block


@dataclass
class Rendered:
    sample: Sample
    image: np.ndarray
    gt_boxes: list[dict]          # [{id, type, box}] — 이미지 픽셀 기준
    blocks: list[Block]
    block_spans: list[tuple[int, int, int, str]]  # (block, start, end, type) — OCR 텍스트 기준
    lost: int                     # OCR에서 사라져 이식하지 못한 스팬 수
    ocr_ms: float
    meta: dict


def generate(n: int, seed: int = 0, engine: OcrEngine | None = None, do_degrade: bool = True,
             split: str = "all") -> Iterator[Rendered]:
    engine = engine or load_engine("auto")
    fakes, r = Fakes(seed), random.Random(seed)
    with browser() as b:
        for _ in range(n):
            sample = make_sample(fakes, split=split)
            doc, meta = to_html(sample, r)
            image, boxes = render(b, doc, meta["width"], meta["dpr"])
            if do_degrade:
                image, boxes = degrade(image, boxes, r)
            t0 = time.perf_counter()
            blocks = merge_lines(run_ocr(engine, image))
            ocr_ms = (time.perf_counter() - t0) * 1e3
            text, _ = blocks_text(blocks)
            spans, lost = transfer_spans(sample.text, sample.spans, text)
            yield Rendered(sample, image, boxes, blocks, split_by_block(spans, blocks), lost, ocr_ms,
                           {**meta, "size": [int(image.shape[1]), int(image.shape[0])]})


def text_only_records(n: int, seed: int, split: str = "all") -> Iterator[dict]:
    """v1 경로: 렌더·OCR 없이 템플릿 텍스트를 빈 줄 기준 블록으로 나눈다. 노이즈는 학습 때 augment로 입힌다."""
    fakes = Fakes(seed)
    for _ in range(n):
        sample = make_sample(fakes, split=split)
        blocks, pos = [], 0
        for part in sample.text.split("\n\n"):
            spans = [[s - pos, e - pos, t] for s, e, t in sample.spans if pos <= s and e <= pos + len(part)]
            blocks.append({"text": part, "spans": spans})
            pos += len(part) + 2
        yield {"kind": sample.kind, "templates": sample.templates, "meta": {"text_only": True, "split": split},
               "blocks": blocks}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=100)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", default="data/synth_v1.jsonl")
    ap.add_argument("--ocr", default="auto")
    ap.add_argument("--text-only", action="store_true", help="v1: 렌더·OCR 생략 (빠름, OCR 노이즈 분포는 못 봄)")
    ap.add_argument("--split", default="train", choices=SPLITS,
                    help="train=학습용(HOLDOUT 제외), holdout=처음 보는 템플릿 평가용")
    args = ap.parse_args()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    if args.text_only:
        with out.open("w", encoding="utf-8") as fp:
            for rec in text_only_records(args.n, args.seed, args.split):
                fp.write(json.dumps(rec, ensure_ascii=False) + "\n")
        print(f"{args.n} text-only samples ({args.split}) → {out}")
        return
    n_spans = n_lost = 0
    with out.open("w", encoding="utf-8") as fp:
        for item in generate(args.n, args.seed, load_engine(args.ocr), split=args.split):
            per_block: dict[int, list] = {}
            for bi, s, e, t in item.block_spans:
                per_block.setdefault(bi, []).append([s, e, t])
            fp.write(json.dumps({"kind": item.sample.kind, "templates": item.sample.templates,
                                 "meta": {**item.meta, "split": args.split}, "blocks": [
                {"text": b.text, "spans": per_block.get(i, [])} for i, b in enumerate(item.blocks)]},
                ensure_ascii=False) + "\n")
            n_spans += len(item.sample.spans)
            n_lost += item.lost
    print(f"{args.n} screens → {out}  spans={n_spans} lost_in_ocr={n_lost} ({n_lost / max(1, n_spans):.1%})")


if __name__ == "__main__":
    main()
