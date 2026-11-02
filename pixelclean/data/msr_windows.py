"""MSR 2026 CSV → Stage 2 학습용 창 파일(<split>.jsonl.gz). loaders/msr.py::load_windows가 읽는 형식.

원래 창 파일은 Zenodo zip을 HTTP로 스트리밍하며 만들었다(저장소 밖 data/analysis/v3/msr_stream.py, git에 없음).
같은 사양을 압축 해제된 CSV에서 다시 만든다: 위치 찾기는 msr.locate()(read_candidates), 후보 앞 800자·뒤 400자 창,
필드 text·start·end·label·secret_type. 후보 생성기로 rule_id·경계를 맞추는 일은 train_v3 안에서 한다.

**실제 유출 값이 들어 있다.** 출력 폴더는 저장소 밖에 두고, 값은 출력하지 않는다(건수만 찍는다).
사용: PIXELCLEAN_MSR_DIR=<Data 폴더> python -m pixelclean.data.msr_windows --out <저장소 밖 창 폴더>
"""
from __future__ import annotations

import argparse
import gzip
import json
from pathlib import Path

from pixelclean.data.loaders.msr import SPLIT_FILES, WINDOW_FILES, data_dir, read_candidates

BEFORE, AFTER = 800, 400
PURPOSE = {"train": "train", "val": "validate", "test": "evaluate", "wild": "evaluate"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--splits", default="train,val,test,wild")
    args = ap.parse_args()
    if (Path.cwd() / ".git").exists() and args.out.resolve().is_relative_to(Path.cwd().resolve()):
        raise SystemExit("창 파일에는 실제 유출 값이 있다 — 저장소 밖 폴더를 지정할 것")
    args.out.mkdir(parents=True, exist_ok=True)
    for split in args.splits.split(","):
        cands, unlocated = read_candidates(data_dir() / SPLIT_FILES[split], PURPOSE[split])
        with gzip.open(args.out / WINDOW_FILES[split], "wt", encoding="utf-8") as fh:
            for c in cands:
                a = max(0, c.start - BEFORE)
                fh.write(json.dumps({"text": c.text[a:c.end + AFTER], "start": c.start - a, "end": c.end - a,
                                     "label": c.label, "secret_type": c.secret_type}, ensure_ascii=False) + "\n")
        print(f"{split}: {len(cands)} windows (positives {sum(c.label for c in cands)}, unlocated {unlocated})")


if __name__ == "__main__":
    main()
