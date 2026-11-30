"""룰북 기준 잡음 벤치마크 보고서: 평가 덤프(evalset --dump)와 생성기의 manifest를 이어 룰북 행·글자 크기·화면 종류별로 묶는다.

    python scripts/bench_report.py --dir evalset/bench_v1 --dump out/bench_v1.jsonl [--base out/bench_v1_before.jsonl] [--json out/x.json]

열: 값 수 · OCR 무오류 비율 · 미탐률 · OCR 무오류 값만의 미탐률(탐지기 몫) · 미탐 단계. --base를 주면 미탐 수의 앞뒤를 같이 낸다.
값 글자는 읽지도 쓰지도 않는다(덤프와 manifest에 없다).
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

LABELS = {"ocr_line": "OCR줄없음", "wrap_tail": "꼬리", "ocr_misread": "OCR오독", "no_candidate": "후보없음",
          "stage2_entropy": "엔트로피만", "stage2": "판별기", "policy": "정책", "narrow": "좁음"}
OCR_STAGES = ("ocr_line", "ocr_misread")


def load(dump: Path, manifest: dict) -> list[dict]:
    """값 하나당 한 줄: 행·사례·화면 조건·OCR 무오류·미탐·단계."""
    out = []
    for line in dump.open(encoding="utf-8"):
        row = json.loads(line)
        meta = manifest[row["file"]]
        full = row["modes"]["full"]
        case = {v["span"]: v["case"] for v in meta["values"]}
        for sp in row["spans"]:
            name = case[sp["span"]]
            stage = full.get("stages", {}).get(sp["span"], [None])[0]
            out.append({"row": name.split(" | ")[0], "case": name, "surface": meta["surface"], "size": meta["size"],
                        "theme": "dark" if meta["dark"] else "light", "exact": bool(sp.get("ocr_exact")),
                        "missed": sp["span"] in full["missed"], "stage": stage, "file": row["file"]})
    return out


def table(title: str, vals: list[dict], key, base: list[dict] | None = None) -> list[str]:
    groups: dict = defaultdict(list)
    for v in vals:
        groups[key(v)].append(v)
    base_miss = Counter(key(v) for v in base if v["missed"]) if base is not None else None
    lines = [f"\n### {title}", "| | 값 | OCR 무오류 | 미탐 | 무오류 값의 미탐 | 미탐 단계 |" + (" 앞 → 뒤 |" if base is not None else ""),
             "| --- | --- | --- | --- | --- | --- |" + (" --- |" if base is not None else "")]
    for g in sorted(groups, key=lambda g: (isinstance(g, str), g)):
        vs = groups[g]
        n, ex = len(vs), sum(v["exact"] for v in vs)
        miss, miss_ex = sum(v["missed"] for v in vs), sum(v["missed"] and v["exact"] for v in vs)
        st = Counter(v["stage"] for v in vs if v["missed"] and v["stage"])
        cells = [str(g), str(n), f"{ex / n:.0%}", f"{miss} ({miss / n:.0%})", f"{miss_ex}/{ex}" + (f" ({miss_ex / ex:.0%})" if ex else ""),
                 " · ".join(f"{LABELS[s]} {c}" for s, c in st.most_common())]
        if base_miss is not None:
            cells.append(f"{base_miss[g]} → {miss}")
        lines.append("| " + " | ".join(cells) + " |")
    return lines


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", type=Path, required=True)
    ap.add_argument("--dump", type=Path, required=True)
    ap.add_argument("--base", type=Path, help="비교할 앞 판의 덤프")
    ap.add_argument("--json", type=Path, help="요약 수치를 JSON으로도 남긴다")
    args = ap.parse_args()
    manifest = {m["file"]: m for m in map(json.loads, (args.dir / "manifest.jsonl").open(encoding="utf-8"))}
    vals = load(args.dump, manifest)
    base = load(args.base, manifest) if args.base else None
    n, ex = len(vals), sum(v["exact"] for v in vals)
    miss, miss_ex = sum(v["missed"] for v in vals), sum(v["missed"] and v["exact"] for v in vals)
    st = Counter(v["stage"] for v in vals if v["missed"])
    ocr_side = sum(c for s, c in st.items() if s in OCR_STAGES)
    out = [f"## 룰북 기준 잡음 벤치마크 — {args.dump.name}",
           f"값 {n}개 · OCR 무오류 {ex}/{n} = {ex / n:.1%} · 미탐 {miss}/{n} = {miss / n:.1%} · 무오류 값의 미탐 {miss_ex}/{ex} = {miss_ex / max(1, ex):.1%}",
           f"미탐 {miss}건의 몫: OCR {ocr_side} ({ocr_side / max(1, miss):.0%}) · 탐지 {miss - ocr_side} ({(miss - ocr_side) / max(1, miss):.0%}) — "
           + " · ".join(f"{LABELS.get(s, s)} {c}" for s, c in st.most_common())]
    if base is not None:
        b_miss = sum(v["missed"] for v in base)
        out.append(f"앞 판 대비: 미탐 {b_miss} → {miss}, 무오류 값의 미탐 {sum(v['missed'] and v['exact'] for v in base)} → {miss_ex}")
    out += table("글자 크기별 (CSS px)", vals, lambda v: v["size"], base)
    out += table("화면 종류 · 테마별", vals, lambda v: f"{v['surface']} {v['theme']}", base)
    out += table("룰북 행별", vals, lambda v: v["row"], base)
    out += table("사례별 — 미탐이 있는 것만", [v for v in vals if any(w["missed"] and w["case"] == v["case"] for w in vals)], lambda v: v["case"], base)
    # 가리면 안 되는 값: 덤프의 decoy_masked(있을 때)
    decoy = Counter()
    decoy_n = Counter()
    for line in args.dump.open(encoding="utf-8"):
        row = json.loads(line)
        names = {v["span"]: v["case"][6:] for v in manifest[row["file"]]["values"] if v["case"].startswith("decoy:")}
        for sid, name in names.items():
            decoy_n[name] += 1
            decoy[name] += sid in row["modes"]["full"].get("decoy_masked", [])
    if decoy_n:
        out += ["\n### 가리면 안 되는 값 (룰북 \"안 가리는 것\")", "| 사례 | 값 | 가린 것 |", "| --- | --- | --- |"]
        out += [f"| {k} | {decoy_n[k]} | {decoy[k]} |" for k in sorted(decoy_n)]
        out.append(f"| 합계 | {sum(decoy_n.values())} | {sum(decoy.values())} |")
    print("\n".join(out))
    if args.json:
        args.json.write_text(json.dumps({"values": n, "ocr_exact": ex, "missed": miss, "missed_exact": miss_ex, "stages": dict(st),
                                         "decoys": sum(decoy_n.values()), "decoys_masked": sum(decoy.values())}, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
