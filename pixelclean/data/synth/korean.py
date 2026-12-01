"""한국어 문맥 합성 (Stage 1 병렬 실험용): 한국어 문장 틀(채팅·메일·주석·이슈·위키)에 가짜 값을 채워 학습 JSONL을 만든다.

    python -m pixelclean.data.synth.korean --n 3000 --split train --out data/ko_train.jsonl
    python -m pixelclean.data.synth.korean --n 300 --split holdout --out data/ko_holdout.jsonl

문장 틀 레코드(JSONL): {"id", "genre", "split": "train"|"holdout", "blocks": ["줄\\n줄", ...]}
- 블록 하나 = OCR 블록 하나(말풍선·문단). {슬롯}은 templates.FIELDS 이름, 한 줄 전체가 {pem}이면 개인 키 본문.
  리터럴 중괄호는 {{ }}. 값은 fakes가 채우므로 문장 틀에 실제 값처럼 보이는 문자열을 쓰지 않는다.
- 라벨 기준은 docs/REDTEAM_GUIDE.md 4절: 값만(조사·따옴표 제외). 조사는 슬롯 바깥에 쓰면 저절로 그렇게 된다.
- 시크릿 없는 틀(값 없이 시크릿 얘기만, 예시값, 해시)도 섞는다 — 오탐 억제용.
출력 형식은 build.py --text-only와 같다. holdout 틀의 템플릿 id(ko/holdout/…)는 train.py가 학습에서 막는다.
"""
from __future__ import annotations

import argparse
import json
import random
from collections import Counter
from pathlib import Path

from pixelclean.data.synth.fakes import Fakes
from pixelclean.data.synth.templates import Sample, finalize, render_lines
from pixelclean.schema import SECRET_TYPES

CARRIERS = Path(__file__).with_name("ko_carriers.jsonl")


def load_carriers(path: str | Path = CARRIERS, split: str = "train") -> list[dict]:
    rows = [json.loads(l) for l in Path(path).read_text(encoding="utf-8").split("\n") if l.strip()]
    return [c for c in rows if c["split"] == split]


def make_record(carrier: dict, f: Fakes) -> dict:
    blocks = []
    for raw in carrier["blocks"]:
        s = finalize(Sample(kind=carrier["genre"], lines=render_lines(raw.split("\n"), f)))
        blocks.append({"text": s.text, "spans": [list(x) for x in s.spans]})
    return {"kind": f"ko-{carrier['genre']}", "templates": [f"ko/{carrier['split']}/{carrier['id']}"],
            "meta": {"text_only": True, "split": carrier["split"]}, "blocks": blocks}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--carriers", default=str(CARRIERS))
    ap.add_argument("--n", type=int, default=3000)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--split", default="train", choices=("train", "holdout"))
    ap.add_argument("--out", default="data/ko_train.jsonl")
    args = ap.parse_args()
    carriers = load_carriers(args.carriers, args.split)
    f, r = Fakes(args.seed), random.Random(args.seed)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    types, negatives = Counter(), 0
    with out.open("w", encoding="utf-8") as fp:
        for _ in range(args.n):
            rec = make_record(r.choice(carriers), f)
            spans = [s for b in rec["blocks"] for s in b["spans"]]
            types.update(s[2] for s in spans)
            negatives += not any(s[2] in SECRET_TYPES for s in spans)
            fp.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(f"{args.n} screens from {len(carriers)} carriers ({args.split}) → {out}  "
          f"no-secret={negatives / max(1, args.n):.0%}  spans={dict(types)}")


if __name__ == "__main__":
    main()
