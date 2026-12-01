"""레드팀 세트 제출 전 검사 — 넣은 값(values.tsv)과 사람이 그린 라벨(*.json)을 OCR 없이 대조한다(docs/REDTEAM_GUIDE.md 6절).

    python -m pixelclean.eval.redteam_check redteam/R1/real

잡는 것: 그림·라벨 짝 없음, 허용 밖 타입, 넣었는데 라벨 없음, 타입 다름, 값 목록에 없는 가림 라벨.
문제가 하나라도 있으면 종료 코드 1. 평가셋 값은 가짜라 출력해도 된다.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

from pixelclean.schema import AUX_TYPES, SECRET_TYPES

ALLOWED = (*SECRET_TYPES, *AUX_TYPES, "share_link")  # 개인정보는 이번 평가 범위 밖


def norm(s: str) -> str:
    return "".join(s.split())


def check(folder: Path) -> list[str]:
    out = []
    pngs = {p.stem for p in folder.glob("*.png")}
    jsons = {p.stem for p in folder.glob("*.json")}
    out += [f"{s}.png: 라벨 JSON 없음" for s in sorted(pngs - jsons)]
    out += [f"{s}.json: 그림 없음" for s in sorted(jsons - pngs)]

    labeled: dict[str, list[tuple[str, str]]] = {}  # 파일 → [(정규화한 값, 타입)] — 값(span)마다 하나. 같은 값이 두 번이면 두 개
    pem: dict[str, int] = defaultdict(int)
    for stem in sorted(pngs & jsons):
        ann = json.loads((folder / f"{stem}.json").read_text(encoding="utf-8"))
        if ann["image"]["file"] != f"{stem}.png":
            out.append(f"{stem}.json: image.file이 {ann['image']['file']}")
        spans = {}
        for b in ann["boxes"]:
            if b["type"] not in ALLOWED:
                out.append(f"{stem}.json: 허용 밖 타입 {b['type']} ({b.get('text', '')})")
            spans.setdefault(b["span_id"], b)
        labeled[f"{stem}.png"] = [(norm(b.get("text", "")), b["type"]) for b in spans.values() if b["type"] != "private_key"]
        pem[f"{stem}.png"] = sum(b["type"] == "private_key" for b in spans.values())

    values = defaultdict(list)
    with (folder / "values.tsv").open(encoding="utf-8") as fh:
        for r in csv.DictReader(fh, delimiter="	"):
            values[r["file"]].append((r["type"], r["value"]))
    for file in sorted(set(values) - set(labeled)):
        out.append(f"{file}: values.tsv에 있지만 그림·라벨 없음")
    for file, left in sorted(labeled.items()):
        left = list(left)   # 값 한 줄이 라벨 하나를 쓴다 — 한 화면에 같은 값을 두 번 넣고 한 곳만 라벨하면 걸린다
        for typ, value in values.get(file, []):
            if typ == "private_key":  # PEM은 줄마다 값이 달라 글자 대조 대신 스팬 개수만 본다
                pem[file] -= 1
                continue
            same = [x for x in left if x[0] == norm(value)]
            if not same:
                out.append(f"{file}: 넣었는데 라벨 없음 — {typ} {value}")
                continue
            hit = next((x for x in same if x[1] == typ), same[0])
            left.remove(hit)
            if hit[1] != typ:
                out.append(f"{file}: 타입 다름 — values {typ} / 라벨 {hit[1]} {value}")
        if pem[file] < 0:
            out.append(f"{file}: private_key 라벨이 {-pem[file]}개 모자람")
        elif pem[file] > 0:
            out.append(f"{file}: 값 목록에 없는 private_key 라벨 {pem[file]}개")
        out += [f"{file}: 값 목록에 없는 가림 라벨 — {t} {v}" for v, t in left if t in SECRET_TYPES]
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", type=Path)
    problems = check(ap.parse_args().folder)
    print("\n".join(problems) if problems else "문제 없음")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
