"""텍스트 레벨 ablation: 합성 텍스트(선택적으로 OCR 노이즈)에서 모드별 지표 표를 만든다.

    python -m pixelclean.eval.ablation --n 500 --noise 0.03

합성 인도메인 수치는 낙관적이다 — KPI는 반드시 독립 평가셋 500장에서 낸다. 이 스크립트는 회귀 확인용.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from pixelclean.data.augment import ocr_noise
from pixelclean.data.synth.fakes import Fakes
from pixelclean.data.synth.templates import SPLITS, make_sample
from pixelclean.detect.pipeline import Stage1Fn, detect
from pixelclean.detect.rules.structural import slot_of
from pixelclean.eval.metrics import OVERLAP, Counts, ablation_table, covered_ratio
from pixelclean.schema import AUX_TYPES, PII_TYPES, SECRET_TYPES

MODES = ("rules", "rules+entropy", "rules+struct", "rules+ai", "full")


def load_jsonl(path: str) -> list[tuple[list[str], list[list[tuple[int, int, str]]]]]:
    """build.py 형식 JSONL → 화면별 (블록 텍스트들, 블록별 정답 스팬). OCR을 실제로 통과한 텍스트로 평가할 때 쓴다."""
    screens = []
    for line in Path(path).read_text(encoding="utf-8").split("\n"):  # splitlines()는  에서도 끊는다
        if not line.strip():
            continue
        blocks = json.loads(line)["blocks"]
        screens.append(([b["text"] for b in blocks], [[tuple(s) for s in b["spans"]] for b in blocks]))
    return screens


def run(n: int = 300, noise: float = 0.0, seed: int = 0, stage1: Stage1Fn | None = None,
        jsonl: str | None = None, split: str = "holdout") -> dict[str, dict]:
    if jsonl:
        screens = load_jsonl(jsonl)
    else:
        f = Fakes(seed)
        samples = [make_sample(f, split=split) for _ in range(n)]
        screens = [([ocr_noise(s.text, noise, seed=seed + i) if noise else s.text], [s.spans])
                   for i, s in enumerate(samples)]
    rows = {}
    for mode in MODES:
        if "ai" in mode and stage1 is None and mode != "full":
            continue  # Stage 1 가중치가 없으면 rules+ai 행은 rules와 같아 의미가 없다
        counts, counts_mvp, missed_slots = Counts(), Counts(), Counter()
        for texts, gold in screens:
            spans = detect(texts, mode=mode, stage1=stage1, scope="all")   # 확장 클래스(개인정보) 표도 내므로 기본 범위(mvp)를 쓰지 않는다
            # 화면 단위로 집계해야 zero-leak이 "이미지당"이 된다: 블록 오프셋을 화면 전체 오프셋으로 편다
            offsets = [sum(len(t) + 1 for t in texts[:i]) for i in range(len(texts))]
            g_all = [(s + offsets[i], e + offsets[i], t) for i, g in enumerate(gold) for s, e, t in g]
            p_all = [(sp.start + offsets[sp.block], sp.end + offsets[sp.block], sp.type) for sp in spans]
            counts.add(g_all, p_all)
            # MVP 집계 = 확장 클래스를 끈 상태: 정답은 시크릿 5종(+오탐 귀속용 보조 클래스)만, 예측도 5종만 남긴다
            p_secret = [p for p in p_all if p[2] in SECRET_TYPES]
            counts_mvp.add([g for g in g_all if g[2] in SECRET_TYPES or g[2] in AUX_TYPES], p_secret)
            # 놓친 정답이 어느 '자리'에 있었나 — 후보 생성기가 다음에 덮어야 할 패턴을 가리킨다
            whole = "\n".join(texts)
            for g in g_all:
                if g[2] in SECRET_TYPES and covered_ratio(g, p_secret) < OVERLAP:
                    missed_slots[f"{g[2]}/{slot_of(whole, g[0])}"] += 1
        summary = counts.summary()
        summary["mvp"] = counts_mvp.summary()
        summary["mvp"]["missed_slots"] = dict(missed_slots.most_common())
        rows[mode if stage1 or mode != "full" else "full (no Stage 1)"] = summary
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=300)
    ap.add_argument("--noise", type=float, default=0.0)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--stage1", default=None, help="Stage 1 모델 디렉터리 (없으면 룰 계열만)")
    ap.add_argument("--jsonl", default=None, help="build.py 형식 JSONL로 평가 (학습에 쓰지 않은 파일이어야 한다)")
    ap.add_argument("--split", default="holdout", choices=SPLITS,
                    help="holdout=처음 보는 템플릿(보고용), train=학습 템플릿(암기 정도 비교용)")
    args = ap.parse_args()
    stage1 = None
    if args.stage1:
        from pixelclean.detect.model.infer import load_stage1
        stage1 = load_stage1(args.stage1)
    rows = run(args.n, args.noise, args.seed, stage1, args.jsonl, args.split)
    print(f"templates: {'jsonl ' + args.jsonl if args.jsonl else args.split}")
    print("\n### 전체 클래스 (확장 포함)")
    print(ablation_table(rows, SECRET_TYPES + PII_TYPES))
    print("\n### MVP 5종만 (확장 클래스 예측·정답 제외) — 보고용")
    print(ablation_table({m: s["mvp"] for m, s in rows.items()}, SECRET_TYPES))
    for mode, s in rows.items():
        print(f"\n[{mode}] gold={s['n_gold']} pred={s['n_pred']} fp_sources={s['fp_sources']}")
        print(f"  오탐을 찍은 타입: {s['fp_by_pred_type']}")
        print(f"  MVP: gold={s['mvp']['n_gold']} pred={s['mvp']['n_pred']} fp={s['mvp']['fp_by_pred_type']}")
        print(f"  MVP 미탐 (타입/자리): {s['mvp']['missed_slots']}")


if __name__ == "__main__":
    main()
