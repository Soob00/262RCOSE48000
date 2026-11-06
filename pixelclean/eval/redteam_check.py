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

    labeled: dict[str, dict[str, str]] = {}  # 파일 → 정규화한 값 → 타입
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
        labeled[f"{stem}.png"] = {norm(b.get("text", "")): b["type"] for b in spans.values()}
        pem[f"{stem}.png"] = sum(b["type"] == "private_key" for b in spans.values())

    values = defaultdict(list)
    with (folder / "values.tsv").open(encoding="utf-8") as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            values[r["file"]].append((r["type"], r["value"]))
    for file, rows in sorted(values.items()):
        got = labeled.get(file)
        if got is None:
            out.append(f"{file}: values.tsv에 있지만 그림·라벨 없음")
            continue
        for typ, value in rows:
            if typ == "private_key":  # PEM은 줄마다 값이 달라 글자 대조 대신 스팬 개수만 본다
                pem[file] -= 1
            elif norm(value) not in got:
                out.append(f"{file}: 넣었는데 라벨 없음 — {typ} {value}")
            elif got[norm(value)] != typ:
                out.append(f"{file}: 타입 다름 — values {typ} / 라벨 {got[norm(value)]} {value}")
        if pem[file] < 0:
            out.append(f"{file}: private_key 라벨이 {-pem[file]}개 모자람")
    for file, got in sorted(labeled.items()):
        listed = {norm(v) for t, v in values.get(file, []) if t != "private_key"}
        out += [f"{file}: 값 목록에 없는 가림 라벨 — {t} {v}" for v, t in got.items()
                if t in SECRET_TYPES and t != "private_key" and v not in listed]
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", type=Path)
    problems = check(ap.parse_args().folder)
    print("\n".join(problems) if problems else "문제 없음")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
