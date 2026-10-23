"""데이터셋 로더 레지스트리. 하나의 데이터셋 = 하나의 역할 — 평가 전용 데이터를 학습 용도로 열면 에러를 낸다.

팀의 기존 로더(load_kdpii.py, load_ai4privacy.py, load_spy.py)는 이 저장소에 없어서, 여기 어댑터는
"원본 레코드(dict) 이터러블 → Example" 변환만 맡는다. 기존 로더가 레코드를 내주면 그대로 연결된다.
레코드 필드명은 공개 데이터 카드 기준 가정이며 기존 로더와 대조가 필요하다.
"""
from __future__ import annotations

from typing import Callable, Iterable, Iterator, Literal

from pixelclean.data.to_char_bio import Example, from_fragments, from_spans, from_token_bio

Purpose = Literal["train", "validate", "evaluate"]

ROLES: dict[str, tuple[Purpose, ...]] = {
    "synth": ("train",),
    "ai4privacy": ("train",),
    "bigcode_pii": ("train",),
    "kdpii": ("validate", "evaluate"),   # 한국어 외부 검증 — 학습 금지
    "spy": ("evaluate",),                # OOD 평가 전용 — 학습 금지
    "evalset500": ("evaluate",),
    # MSR 2026 이슈 리포트 벤치마크(loaders/msr.py) — 저자 분할을 그대로 따른다. test·wild는 학습 금지
    "msr_issues_train": ("train", "validate"),
    "msr_issues_test": ("evaluate",),
    "msr_issues_wild": ("evaluate",),
}


def check_role(dataset: str, purpose: Purpose) -> None:
    if purpose not in ROLES[dataset]:
        raise PermissionError(f"{dataset}는 {ROLES[dataset]} 용도 전용이다. {purpose!r} 용도로 쓸 수 없다.")


def adapt_ai4privacy(records: Iterable[dict], language: str = "English") -> Iterator[Example]:
    """pii-masking-300k: source_text + privacy_mask[{start, end, label}]."""
    for r in records:
        if language and r.get("language") not in (None, language):
            continue
        yield from_spans(r["source_text"], [(m["start"], m["end"], m["label"]) for m in r["privacy_mask"]],
                         "ai4privacy")


def adapt_kdpii(records: Iterable[dict]) -> Iterator[Example]:
    """Zenodo 원본: sentence + PII_set[{form, label, begin, end}] (end 미포함). tokens+tags·entities 형태도 받는다."""
    for r in records:
        if "PII_set" in r:
            yield from_spans(r["sentence"], [(p["begin"], p["end"], p["label"]) for p in r["PII_set"]], "kdpii")
        elif "entities" in r:
            yield from_spans(r["text"], [(e["start"], e["end"], e["label"]) for e in r["entities"]], "kdpii")
        else:
            yield from_token_bio(r["tokens"], r["tags"], "kdpii")


def adapt_spy(records: Iterable[dict]) -> Iterator[Example]:
    """fragments 형태: [(조각, 레이블|None)] — 플레이스홀더를 Faker 값으로 치환한 뒤의 조각 나열."""
    for r in records:
        yield from_fragments(r["fragments"], "spy")


ADAPTERS: dict[str, Callable[..., Iterator[Example]]] = {
    "ai4privacy": adapt_ai4privacy, "kdpii": adapt_kdpii, "spy": adapt_spy,
}


def load(dataset: str, records: Iterable[dict], purpose: Purpose, **kwargs) -> Iterator[Example]:
    check_role(dataset, purpose)
    return ADAPTERS[dataset](records, **kwargs)
