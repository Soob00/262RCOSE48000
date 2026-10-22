"""데이터셋마다 다른 세 가지 라벨 표현을 문자 단위 BIO로 통일한다.

- 스팬 오프셋: (start, end, label)            — ai4privacy privacy_mask, 합성 데이터
- 토큰 BIO:    tokens + tags                   — CoNLL류
- fragments:   [(텍스트 조각, label|None), …]  — 조각을 이어 붙이면 원문이 되는 형태
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Optional, Sequence

import yaml

LABEL_MAP_PATH = Path(__file__).with_name("label_map.yaml")


@dataclass
class Example:
    text: str
    spans: list[tuple[int, int, str]]  # 15클래스 기준, 겹침 없음, start 오름차순
    source: str = ""


@lru_cache(maxsize=1)
def label_maps() -> dict[str, dict[str, Optional[str]]]:
    return yaml.safe_load(LABEL_MAP_PATH.read_text(encoding="utf-8"))["datasets"]


def map_label(dataset: str, label: str) -> Optional[str]:
    """15클래스 타입 또는 None(버림). 매핑표에 없는 레이블은 조용히 버리지 않고 에러를 낸다."""
    table = label_maps()[dataset]
    key = label[2:] if label[:2] in ("B-", "I-") else label
    if key not in table:
        raise KeyError(f"{dataset}: label_map.yaml에 없는 레이블 {key!r}")
    return table[key]


def spans_to_bio(text: str, spans: Iterable[tuple[int, int, str]]) -> list[str]:
    tags = ["O"] * len(text)
    for start, end, typ in sorted(spans):
        if not 0 <= start < end <= len(text):
            raise ValueError(f"스팬 범위 오류: {(start, end, typ)} / len={len(text)}")
        if any(t != "O" for t in tags[start:end]):
            continue  # 겹치는 스팬은 먼저 온 것을 유지
        tags[start] = f"B-{typ}"
        tags[start + 1:end] = [f"I-{typ}"] * (end - start - 1)
    return tags


def bio_to_spans(tags: Sequence[str]) -> list[tuple[int, int, str]]:
    spans, start, cur = [], 0, None
    for i, tag in enumerate(list(tags) + ["O"]):
        typ = tag[2:] if tag != "O" else None
        if cur is not None and (tag == "O" or tag.startswith("B-") or typ != cur):
            spans.append((start, i, cur))
            cur = None
        if typ is not None and cur is None:
            start, cur = i, typ
    return spans


def from_spans(text: str, spans: Iterable[tuple[int, int, str]], dataset: str) -> Example:
    mapped = [(s, e, map_label(dataset, l)) for s, e, l in spans]
    return Example(text, sorted((s, e, t) for s, e, t in mapped if t), dataset)


def from_token_bio(tokens: Sequence[str], tags: Sequence[str], dataset: str, joiner: str = " ") -> Example:
    """토큰을 joiner로 이어 원문을 복원하고, 같은 엔티티의 연속 토큰은 사이 공백까지 한 스팬으로 묶는다."""
    text, spans, pos = [], [], 0
    cur: list | None = None
    for i, (tok, tag) in enumerate(zip(tokens, tags)):
        if i:
            text.append(joiner)
            pos += len(joiner)
        typ = None if tag == "O" else map_label(dataset, tag)
        if cur and typ == cur[2] and tag.startswith("I-"):
            cur[1] = pos + len(tok)
        else:
            if cur:
                spans.append(tuple(cur))
            cur = [pos, pos + len(tok), typ] if typ else None
        text.append(tok)
        pos += len(tok)
    if cur:
        spans.append(tuple(cur))
    return Example("".join(text), spans, dataset)


def from_fragments(fragments: Iterable[tuple[str, Optional[str]]], dataset: str) -> Example:
    text, spans, pos = [], [], 0
    for frag, label in fragments:
        typ = map_label(dataset, label) if label else None
        if typ and frag:
            spans.append((pos, pos + len(frag), typ))
        text.append(frag)
        pos += len(frag)
    return Example("".join(text), spans, dataset)


def to_char_bio(example: Example) -> tuple[list[str], list[str]]:
    """(문자 리스트, 태그 리스트) — Stage 1 학습 포맷."""
    return list(example.text), spans_to_bio(example.text, example.spans)
