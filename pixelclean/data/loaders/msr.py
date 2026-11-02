"""MSR 2026 이슈 리포트 벤치마크 로더 (Ahmed et al., arXiv:2410.23657, Zenodo 10.5281/zenodo.17430335, CC BY 4.0).

정규식이 GitHub 이슈에서 뽑은 "시크릿처럼 보이는 문자열"을 사람이 진짜(1)/오탐(0)으로 라벨링한 **후보 단위** 데이터다.
우리 Stage 2(후보 진위 판별)와 정확히 같은 문제이고, 정규식이 놓친 시크릿은 들어 있지 않으므로 재현율 평가에는 못 쓴다.

CSV 컬럼: candidate_string, text(이슈 본문 전체), label. test_wild.csv에는 secret_type도 있다.
**실제 유출 값이 들어 있다.** 저장소 밖(PIXELCLEAN_MSR_DIR)에 두고, 후보·본문 값은 어디에도 출력·저장하지 않는다.
"""
from __future__ import annotations

import csv
import os
import re
from dataclasses import dataclass
from pathlib import Path

from pixelclean.data.loaders import Purpose, check_role
from pixelclean.schema import NL

DATA_DIR_ENV = "PIXELCLEAN_MSR_DIR"
ROLE_BY_FILE = {
    "train.csv": "msr_issues_train", "val.csv": "msr_issues_train",
    "test.csv": "msr_issues_test", "test_wild.csv": "msr_issues_wild",
}
SPLIT_FILES = {"train": "train.csv", "val": "val.csv", "test": "test.csv", "wild": "test_wild.csv"}


@dataclass
class Candidate:
    text: str
    start: int
    end: int
    label: int          # 1 = 진짜 시크릿, 0 = 오탐(플레이스홀더·예시·무관)
    secret_type: str = ""


def data_dir() -> Path:
    d = os.environ.get(DATA_DIR_ENV)
    if not d:
        raise FileNotFoundError(f"{DATA_DIR_ENV}가 없다. MSR 2026 Data/ 폴더(저장소 밖) 경로를 넣을 것")
    return Path(d)


def locate(text: str, cand: str) -> tuple[int, int] | None:
    """본문에서 후보 문자열의 첫 위치. 정확히 → 따옴표 벗겨서 → 공백 무시(test.csv의 31%가 공백·줄바꿈만 다르다) 순."""
    for c in (cand, cand.strip(), cand.strip().strip("\"'`")):
        if c:
            i = text.find(c)
            if i != -1:
                return i, i + len(c)
    compact = re.sub(r"\s+", "", cand.strip().strip("\"'`"))
    if len(compact) < 4:
        return None
    m = re.compile(r"\s*".join(map(re.escape, compact))).search(text)
    return (m.start(), m.end()) if m else None


def read_candidates(path: Path, purpose: Purpose, limit: int = 0) -> tuple[list[Candidate], int]:
    """(후보 목록, 본문에서 위치를 못 찾아 버린 수). 파일 이름으로 역할을 정해 check_role을 통과해야 읽는다."""
    check_role(ROLE_BY_FILE[path.name], purpose)
    csv.field_size_limit(1 << 30)
    out, unlocated = [], 0
    with path.open(encoding="utf-8", errors="replace", newline="") as fp:
        for row in csv.DictReader(fp):
            text = (row.get("text") or "").replace("\r\n", NL).replace("\r", NL)
            pos = locate(text, row.get("candidate_string") or "")
            if pos is None:
                unlocated += 1
                continue
            out.append(Candidate(text, pos[0], pos[1], int(row["label"]), row.get("secret_type") or ""))
            if limit and len(out) >= limit:
                break
    return out, unlocated


def load_split(split: str, purpose: Purpose, limit: int = 0) -> tuple[list[Candidate], int]:
    return read_candidates(data_dir() / SPLIT_FILES[split], purpose, limit)


# ---- 스트리밍 추출한 창 파일 (2026-10-27) ----
# 원본 CSV(압축 해제 240MB)를 디스크에 둘 수 없어 Zenodo zip을 HTTP로 스트리밍하며 후보 주변 창(앞 800자·뒤 400자)만
# <split>.jsonl.gz로 저장했다(data/analysis/v3/msr_stream.py). 위치 찾기는 위 locate()와 같다. 값은 여기서도 출력하지 않는다.
WINDOW_FILES = {"train": "train.jsonl.gz", "val": "val.jsonl.gz", "test": "test.jsonl.gz", "wild": "test_wild.jsonl.gz"}
_WINDOW_ROLE = {"train": "msr_issues_train", "val": "msr_issues_train", "test": "msr_issues_test", "wild": "msr_issues_wild"}


def load_windows(split: str, purpose: Purpose, directory: Path | None = None, limit: int = 0) -> list[Candidate]:
    import gzip
    import json
    check_role(_WINDOW_ROLE[split], purpose)
    d = directory or Path(os.environ.get("PIXELCLEAN_MSR_WINDOWS", ""))
    out = []
    with gzip.open(d / WINDOW_FILES[split], "rt", encoding="utf-8") as fp:
        for line in fp:
            r = json.loads(line)
            out.append(Candidate(r["text"], r["start"], r["end"], int(r["label"]), r.get("secret_type", "")))
            if limit and len(out) >= limit:
                break
    return out
