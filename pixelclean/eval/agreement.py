"""이중 라벨 일치도 — 같은 화면을 두 사람이 따로 라벨한 두 폴더를 비교한다(docs/REDTEAM_GUIDE.md 6절).

    python -m pixelclean.eval.agreement <A 폴더> <B 폴더> --out disagreements.tsv

스팬(span_id) 단위로 짝을 짓는다. 서로의 박스 면적을 80%(평가기와 같은 OVERLAP) 이상 덮으면 같은 범위다.
판정: 일치 / 타입 다름 / 범위 다름(겹치지만 80% 미만) / A만 / B만. 불일치 줄은 TSV로 내보내 판정자가 정한다.
평가셋 값은 가짜라 출력해도 된다(contracts.md 6절).
"""
from __future__ import annotations

import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

from pixelclean.eval.metrics import OVERLAP, box_coverage, box_iou, cohen_kappa
from pixelclean.schema import PII_TYPES, SECRET_TYPES


def group(typ: str) -> str:
    """라벨 전용 타입(share_link 등)은 회색으로 본다."""
    return "가림" if typ in SECRET_TYPES else "개인정보" if typ in PII_TYPES else "회색"


def load_spans(path: Path) -> list[dict]:
    spans: dict[str, dict] = defaultdict(lambda: {"boxes": []})
    for b in json.loads(path.read_text(encoding="utf-8"))["boxes"]:
        s = spans[b["span_id"]]
        s.update(type=b["type"], text=b.get("text", ""))
        s["boxes"].append(tuple(b["box"]))
    return list(spans.values())


def coverage(x: dict, y: dict) -> float:
    """x 박스 면적 중 y 박스들이 덮은 비율(면적 가중)."""
    areas = [w * h for _, _, w, h in x["boxes"]]
    return sum(a * box_coverage(b, y["boxes"]) for a, b in zip(areas, x["boxes"])) / max(1e-9, sum(areas))


def compare(a: list[dict], b: list[dict]) -> list[tuple[str, dict | None, dict | None]]:
    """(판정, A 스팬, B 스팬). 겹치는 쌍을 덮임이 큰 순서로 하나씩 짝짓는다."""
    pairs = sorted(((min(coverage(x, y), coverage(y, x)), i, j) for i, x in enumerate(a) for j, y in enumerate(b)
                    if any(box_iou(p, q) > 0 for p in x["boxes"] for q in y["boxes"])), reverse=True)
    used_a, used_b, out = set(), set(), []
    for cov, i, j in pairs:
        if i in used_a or j in used_b:
            continue
        used_a.add(i)
        used_b.add(j)
        verdict = "범위 다름" if cov < OVERLAP else "일치" if a[i]["type"] == b[j]["type"] else "타입 다름"
        out.append((verdict, a[i], b[j]))
    out += [("A만", x, None) for i, x in enumerate(a) if i not in used_a]
    out += [("B만", None, y) for j, y in enumerate(b) if j not in used_b]
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("a", type=Path)
    ap.add_argument("b", type=Path)
    ap.add_argument("--out", type=Path, default=Path("disagreements.tsv"))
    args = ap.parse_args()
    names_a = {p.name for p in args.a.glob("*.json")}
    names_b = {p.name for p in args.b.glob("*.json")}
    if names_a ^ names_b:
        print(f"한쪽에만 있는 라벨 {len(names_a ^ names_b)}개(집계에서 뺌): {sorted(names_a ^ names_b)[:10]}")

    verdicts, mvp = Counter(), Counter()
    ga, gb, rows = [], [], []
    for name in sorted(names_a & names_b):
        for verdict, x, y in compare(load_spans(args.a / name), load_spans(args.b / name)):
            verdicts[verdict] += 1
            if any(s and s["type"] in SECRET_TYPES for s in (x, y)):
                mvp[verdict] += 1
            ga.append(group(x["type"]) if x else "없음")
            gb.append(group(y["type"]) if y else "없음")
            if verdict != "일치":
                rows.append([name, verdict, x["type"] if x else "", x["text"] if x else "",
                             y["type"] if y else "", y["text"] if y else ""])

    def line(c: Counter) -> str:
        n = sum(c.values())
        return f"{n}개 — " + " · ".join(f"{k} {c[k]}" for k in ("일치", "타입 다름", "범위 다름", "A만", "B만")) + \
            f" → 일치율 {c['일치'] / max(1, n):.1%}"

    print(f"화면 {len(names_a & names_b)}장")
    print(f"전체 스팬 {line(verdicts)}")
    print(f"MVP 5종이 걸린 스팬 {line(mvp)}")
    if ga:
        print(f"가림·회색·개인정보·없음 κ = {cohen_kappa(ga, gb):.3f}")
    with args.out.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t")
        w.writerow(["file", "verdict", "a_type", "a_text", "b_type", "b_text", "final"])
        w.writerows(rows)
    print(f"불일치 {len(rows)}줄 → {args.out} (final 칸에 판정을 적는다)")


if __name__ == "__main__":
    main()
