"""원문 라벨을 OCR 텍스트로 이식한다: 문자 정렬(difflib)로 원문 오프셋 → OCR 오프셋 표를 만든다."""
from __future__ import annotations

from difflib import SequenceMatcher

from pixelclean.schema import NL, Block

SpanT = tuple[int, int, str]


def offset_map(source: str, target: str) -> list[int | None]:
    """source의 각 문자에 대응하는 target 인덱스. OCR이 빠뜨린 문자는 None."""
    mapping: list[int | None] = [None] * len(source)
    sm = SequenceMatcher(None, source, target, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                mapping[i1 + k] = j1 + k
        elif tag == "replace":  # 오인식 구간은 비례 배분
            for k in range(i2 - i1):
                mapping[i1 + k] = j1 + min(j2 - j1 - 1, k * (j2 - j1) // (i2 - i1))
    return mapping


def transfer_spans(source: str, spans: list[SpanT], target: str, min_kept: float = 0.5) -> tuple[list[SpanT], int]:
    """(target 기준 스팬, 이식 실패 수). 스팬 문자의 절반 이상이 OCR에서 사라졌으면 실패로 센다."""
    mapping = offset_map(source, target)
    out, lost = [], 0
    for start, end, typ in spans:
        hits = [m for m in mapping[start:end] if m is not None]
        if len(hits) < min_kept * (end - start):
            lost += 1
            continue
        out.append((min(hits), max(hits) + 1, typ))
    return out, lost


def blocks_text(blocks: list[Block]) -> tuple[str, list[int]]:
    """블록들을 NL로 이은 전체 텍스트와 블록별 시작 오프셋."""
    starts, pos = [], 0
    for b in blocks:
        starts.append(pos)
        pos += len(b.text) + len(NL)
    return NL.join(b.text for b in blocks), starts


def split_by_block(spans: list[SpanT], blocks: list[Block]) -> list[tuple[int, int, int, str]]:
    """전체 텍스트 기준 스팬 → (블록 인덱스, 블록 내 start, end, type). 블록을 가로지르면 블록별로 자른다."""
    _, starts = blocks_text(blocks)
    out = []
    for s, e, typ in spans:
        for i, (b, off) in enumerate(zip(blocks, starts)):
            a, z = max(s, off), min(e, off + len(b.text))
            if a < z:
                out.append((i, a - off, z - off, typ))
    return out
