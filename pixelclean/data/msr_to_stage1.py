"""MSR 2026 train 분할 → Stage 1 학습용 JSONL(build.py 형식). 실제 이슈 텍스트로 Stage 1에 '처음 보는 문맥'을 가르친다.

    PIXELCLEAN_MSR_DIR=<Data> python -m pixelclean.data.msr_to_stage1 --synth data/synth_train_v2.jsonl \
        --out <저장소 밖>/stage1_train_msr_synth.jsonl

왜: 템플릿 22개로만 학습한 Stage 1은 학습 템플릿에서 recall 0.996·오탐 19%지만 홀드아웃에서 0.831·오탐 71%다(외움).
임계값을 올려도 오탐이 78% → 56%밖에 안 떨어진다. 부족한 건 모델 크기가 아니라 **텍스트 다양성**이다.
MSR 이슈 본문은 사람이 쓴 실제 텍스트 40k건이고, 그중 사람이 "진짜"라고 확인한 후보가 양성 스팬, 나머지(오탐 후보 포함)는
음성이 된다 — 특히 "시크릿처럼 보이지만 아닌" hard negative 36k개가 오탐을 줄이는 재료다.

한계: 정규식이 놓친 시크릿은 라벨이 없어 음성으로 들어간다(라벨 노이즈). 영어만 있다. 타입은 룰로 추정한다.
**출력 파일에 실제 유출 값이 들어가므로 저장소 밖에 둔다.** 값은 출력하지 않는다.
"""
from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

from pixelclean.data.loaders.msr import Candidate, load_split
from pixelclean.detect.rules import find_structural
from pixelclean.detect.rules.gitleaks import find_gitleaks
from pixelclean.schema import NL

WINDOW = 300  # 후보 앞뒤로 남길 문자 수 — 줄 경계에 맞춰 늘린다
_JWT = re.compile(r"^eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]*$")
_PASSWORD_CTX = re.compile(r"pass(?:word|wd)?|pwd|비밀번호|비번", re.I)


def guess_type(text: str, start: int, end: int) -> str:
    """진짜 후보의 15클래스 타입을 룰로 추정한다. 룰이 못 맞히면 문맥 키워드 → JWT 형식 → api_key."""
    a, b = max(0, start - 200), min(len(text), end + 50)
    for sp in find_structural(text[a:b]) + find_gitleaks(text[a:b]):
        if min(sp.end, end - a) > max(sp.start, start - a):
            return sp.type
    cand = text[start:end]
    if _JWT.match(cand):
        return "token"
    if _PASSWORD_CTX.search(text[max(0, start - 40):start]):
        return "password"
    return "api_key"


def windows_for(text: str, cands: list[Candidate]) -> list[tuple[int, int]]:
    """후보마다 ±WINDOW를 줄 경계로 넓힌 창을 만들고 겹치는 창은 합친다."""
    spans = []
    for c in cands:
        a = text.rfind(NL, 0, max(0, c.start - WINDOW)) + 1
        b = text.find(NL, min(len(text), c.end + WINDOW))
        spans.append((a, len(text) if b == -1 else b))
    spans.sort()
    merged = [spans[0]]
    for a, b in spans[1:]:
        if a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    return merged


def records(cands: list[Candidate]) -> tuple[list[dict], dict]:
    by_issue: dict[str, list[Candidate]] = defaultdict(list)
    for c in cands:
        by_issue[c.text].append(c)
    out, stats = [], {"issues": len(by_issue), "windows": 0, "positive_spans": 0, "negative_only_windows": 0,
                      "types": defaultdict(int)}
    for idx, (text, cs) in enumerate(by_issue.items()):
        for a, b in windows_for(text, cs):
            spans = []
            for c in cs:
                if c.label == 1 and a <= c.start and c.end <= b:
                    typ = guess_type(text, c.start, c.end)
                    spans.append([c.start - a, c.end - a, typ])
                    stats["types"][typ] += 1
            # 윈도우 안 블록 텍스트의 줄바꿈은 그대로 둔다(학습에서 [NL]이 된다)
            out.append({"kind": "issue", "templates": [f"msr/{idx}"], "meta": {"source": "msr_train"},
                        "blocks": [{"text": text[a:b], "spans": spans}]})
            stats["windows"] += 1
            stats["positive_spans"] += len(spans)
            stats["negative_only_windows"] += not spans
    stats["types"] = dict(stats["types"])
    return out, stats


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="저장소 밖 경로 — 실제 유출 값이 들어간다")
    ap.add_argument("--synth", default=None, help="합성 JSONL을 뒤에 이어 붙여 혼합 학습 파일을 만든다")
    ap.add_argument("--n", type=int, default=0, help="MSR 후보 상한 (0=전체)")
    ap.add_argument("--max-negative-windows", type=int, default=0,
                    help="음성 전용 윈도우 상한 (0=전체). 양성:음성 균형을 맞추고 싶을 때")
    args = ap.parse_args()

    cands, unlocated = load_split("train", "train", args.n)
    recs, stats = records(cands)
    if args.max_negative_windows:
        neg = [r for r in recs if not r["blocks"][0]["spans"]][:args.max_negative_windows]
        recs = [r for r in recs if r["blocks"][0]["spans"]] + neg
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    n_synth = 0
    with out.open("w", encoding="utf-8") as fp:
        for r in recs:
            fp.write(json.dumps(r, ensure_ascii=False) + "\n")
        if args.synth:
            for line in Path(args.synth).read_text(encoding="utf-8").split("\n"):
                if line.strip():
                    fp.write(line + "\n")
                    n_synth += 1
    print(f"msr candidates={len(cands)} unlocated={unlocated}  → windows={len(recs)} "
          f"(positive_spans={stats['positive_spans']}, negative_only={stats['negative_only_windows']}, "
          f"types={stats['types']})  + synth={n_synth}  → {out}")


if __name__ == "__main__":
    main()
