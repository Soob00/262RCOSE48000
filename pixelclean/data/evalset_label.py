"""실제 화면 평가셋 자동 라벨링 — 손으로 박스를 그리지 않는다.

1) 값 목록 만들기:  python -m pixelclean.data.evalset_label sheet --n 20 > evalset/values.tsv
2) 캡처하는 사람은 values.tsv의 값을 실제 앱에 붙여 넣고 evalset/<종류>_<번호>.png로 저장한다. 한 값은 한 장에만 쓴다.
3) 라벨:           python -m pixelclean.data.evalset_label label evalset
   → 같은 이름의 .json(docs/contracts.md 6절)과 확인용 .check.png(빨간 박스)를 만든다. 이미 .json이 있으면 건너뛴다.

OCR이 읽은 줄에서 값을 퍼지 매칭해 박스를 잡는다(줄바꿈된 값은 줄마다 박스, span_id는 같게).
OCR이 못 읽은 값은 박스가 안 생긴다 — .check.png에서 붙여 넣은 값에 빨간 박스가 없으면 .json에 직접 넣는다.
정답 텍스트는 OCR이 아니라 values.tsv 원문이다.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from difflib import SequenceMatcher
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from pixelclean.blocks.backmap import _x_range
from pixelclean.blocks.merge import join_fragments
from pixelclean.data.synth.fakes import Fakes
from pixelclean.data.synth.templates import FIELDS
from pixelclean.schema import TextLine

SECRET_FIELDS = [k for k, (t, _) in FIELDS.items()
                 if t in ("api_key", "token", "password", "connection_string")]
PIECE_RATIO = 0.3   # 줄 하나가 값의 30% 이상(또는 PIECE_MAX글자 이상) 맞아야 그 값의 조각으로 본다
PIECE_MAX = 20      # 긴 값(JWT 175자)이 줄바꿈되면 첫 조각이 짧을 수 있다
FULL_RATIO = 0.8    # 조각을 합쳐 값의 80% 이상 덮어야 찾은 것으로 본다 (KPI의 80% 겹침 기준과 같음)


def sheet(n: int, seed: int | None) -> None:
    f = Fakes(seed)
    w = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
    w.writerow(["id", "type", "value"])
    i = 0
    for _ in range(n):
        for field in SECRET_FIELDS:
            typ, method = FIELDS[field]
            w.writerow([f"v{i}", typ, getattr(f, method)()])
            i += 1
        for line in f.private_key_lines()[1:-1]:   # PEM 본문 줄 = 같은 id
            w.writerow([f"v{i}", "private_key", line])
        i += 1


def match(line: str, value: str) -> tuple[int, int, int, int, int] | None:
    """line 안에서 value와 맞는 [a, b), 맞은 글자 수, 그에 대응하는 value 쪽 [va, vb). 3글자 미만 우연 일치는 무시."""
    blocks = [b for b in SequenceMatcher(None, line, value, autojunk=False).get_matching_blocks() if b.size >= 3]
    if not blocks:
        return None
    return (blocks[0].a, blocks[-1].a + blocks[-1].size, sum(b.size for b in blocks),
            blocks[0].b, blocks[-1].b + blocks[-1].size)


def _wrapped_rest(lines: list[TextLine], line: TextLine, rest: str, below: bool) -> tuple | None:
    """줄바꿈으로 잘린 짧은 앞/뒤 조각: 바로 아랫줄 맨 앞(below) 또는 윗줄 맨 끝에서 rest를 찾는다."""
    _, y, _, h = line.box
    for other in lines:
        dy = other.box[1] - y
        if not (0.5 * h < (dy if below else -dy) < 2.5 * h):
            continue
        m = match(other.text, rest) if len(rest) >= 3 else None
        if m and m[2] >= 0.6 * len(rest):
            edge_ok = (len(other.text[:m[0]].strip()) <= 1) if below else (len(other.text[m[1]:].strip(" \"',")) <= 2)
            if edge_ok:
                return other, m
    return None


def label_image(lines: list[TextLine], values: dict[str, list[tuple[str, str]]]) -> list[dict]:
    # 줄마다 가장 많이 맞는 값 하나에만 배정한다 — JWT 헤더처럼 접두어가 같은 값끼리 줄을 나눠 갖지 않게
    found: dict[str, list] = defaultdict(list)
    for line in lines:
        best = None
        for vid, rows in values.items():
            for _, value in rows:
                m = match(line.text, value)
                if m and m[2] >= min(PIECE_RATIO * len(value), PIECE_MAX) and (best is None or m[2] > best[1][2]):
                    best = (vid, m, value)
        if best:
            found[best[0]].append((line, *best[1], best[2]))
    boxes = []
    for vid, pieces in found.items():
        # 값이 한 줄에 온전히(95% 이상 — 줄바꿈된 값의 첫 줄은 대개 이보다 짧다) 있으면 그 줄만 쓴다 — 짧은 값의 3글자 우연 일치(`sarang59`의 `ran` ↔ `transform`,
        # `admin1528!!` ↔ `DB_USER=admin`)가 다른 줄에 박스를 만들던 문제 (v4oss·v4/D, 2026-11-03). 조각 잇기는 줄바꿈된 값에만
        whole = [p for p in pieces if p[3] >= 0.95 * len(p[6])]
        if whole:
            pieces[:] = whole
        # 줄바꿈으로 잘린 짧은 앞/뒤 조각을 먼저 이어 붙이고 나서 80%를 판정한다(카톡 말풍선처럼 좁은 화면)
        for line, a, b, _, va, vb, value in list(pieces) if not whole else []:
            for below, rest in ((True, value[vb:]), (False, value[:va])):
                hit = _wrapped_rest(lines, line, rest, below) if 0 < len(rest) <= PIECE_MAX else None
                if hit and all(hit[0] is not p[0] for p in pieces):
                    pieces.append((hit[0], hit[1][0], hit[1][1], hit[1][2], 0, 0, value))
        if sum(p[3] for p in pieces) < FULL_RATIO * sum(len(v) for _, v in values[vid]):
            continue
        typ = values[vid][0][0]
        for line, a, b, _, _, _, value in pieces:
            x0, x1 = _x_range(line, a, b)
            _, y, _, h = line.box
            boxes.append({"id": f"b{len(boxes)}", "span_id": vid, "type": typ,
                          "box": [round(x0, 1), round(y, 1), round(x1 - x0, 1), round(h, 1)], "text": value})
    return boxes


def label(folder: Path, values_path: Path) -> None:
    """folder/manifest.jsonl이 있으면 장마다 넣은 값만 찾고, 못 찾은 값을 folder/missing.tsv에 남긴다.
    없으면 values.tsv 전체를 모든 장에서 찾는다(사람이 캡처한 경우)."""
    from pixelclean.ocr.engine import load_engine, run_ocr

    manifest = {}
    if (folder / "manifest.jsonl").exists():
        for l in (folder / "manifest.jsonl").open(encoding="utf-8"):
            r = json.loads(l)
            manifest[r["file"]] = r
    shared: dict[str, list[tuple[str, str]]] = defaultdict(list)
    if values_path.exists():
        with values_path.open(encoding="utf-8") as fh:
            for r in csv.DictReader(fh, delimiter="\t"):
                shared[r["id"]].append((r["type"], r["value"]))
    engine = load_engine("auto")
    missing = []
    for png in sorted(folder.glob("*.png")):
        out = png.with_suffix(".json")
        if png.name.endswith(".check.png") or out.exists():
            continue
        meta = manifest.get(png.name, {})
        values = ({v["id"]: [(v["type"], part) for part in v["value"].split("\n")] for v in meta["values"]}
                  if meta else shared)
        img = Image.open(png).convert("RGB")
        boxes = label_image(join_fragments(run_ocr(engine, np.asarray(img))), values)
        if meta:
            got = {b["span_id"] for b in boxes}
            missing += [(png.name, vid, rows[0][0], "\n".join(v for _, v in rows))
                        for vid, rows in values.items() if vid not in got]
        out.write_text(json.dumps({
            "format": "pixelclean-annotation", "version": 1,
            "image": {"file": png.name, "width": img.width, "height": img.height},
            "screen_kind": meta.get("screen_kind", png.stem.split("_")[0]), "conditions": meta.get("conditions", []),
            "split": meta.get("split"), "annotator": "auto", "boxes": boxes,
        }, ensure_ascii=False, indent=1), encoding="utf-8")
        draw = ImageDraw.Draw(img)
        for b in boxes:
            x, y, w, h = b["box"]
            draw.rectangle([x, y, x + w, y + h], outline=(255, 0, 0), width=3)
            draw.text((x, max(0, y - 12)), f'{b["span_id"]} {b["type"]}', fill=(255, 0, 0))
        img.save(png.with_name(png.stem + ".check.png"))
        print(f"{png.name}: {len({b['span_id'] for b in boxes})}개 값, 박스 {len(boxes)}개")
    if manifest:
        with (folder / "missing.tsv").open("a", encoding="utf-8") as fh:
            for row in missing:
                fh.write("\t".join(x.replace("\n", "\\n") for x in row) + "\n")
        print(f"못 찾은 값 {len(missing)}개 → missing.tsv (해당 .check.png를 보고 박스를 직접 넣을 것)")
    else:
        print("conditions(dark/wrapped/occluded/recompressed)는 .json에 직접 적을 것.")
    print(".check.png를 꼭 눈으로 확인.")


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sheet")
    s.add_argument("--n", type=int, default=20, help="종류별 값 개수")
    s.add_argument("--seed", type=int)
    l = sub.add_parser("label")
    l.add_argument("folder", type=Path)
    l.add_argument("--values", type=Path, help="기본: <folder>/values.tsv")
    args = ap.parse_args()
    if args.cmd == "sheet":
        sheet(args.n, args.seed)
    else:
        label(args.folder, args.values or args.folder / "values.tsv")


if __name__ == "__main__":
    main()
