"""Stage 0: gitleaks 규칙 + 한국 식별자 (+ 선택적 엔트로피)."""
from __future__ import annotations

import re

from pixelclean.detect.rules.entropy import find_high_entropy
from pixelclean.detect.rules.gitleaks import find_gitleaks
from pixelclean.detect.rules.korean import find_korean_identifiers
from pixelclean.detect.rules.structural import find_structural_candidates
from pixelclean.schema import Span

# OCR은 "-----"를 "-"나 "—"로 줄여 읽는다. 대시 개수에 관대하게 잡는다.
_DASH = r"[-–—_~]+"
_PEM_BEGIN = re.compile(rf"{_DASH}\s*BEG[I1l]N[ A-Z0-9]*PR[I1l]VATE\s*KEY(?:\s*BLOCK)?\s*{_DASH}")
_PEM_END = re.compile(rf"{_DASH}\s*END[ A-Z0-9]*PR[I1l]VATE\s*KEY(?:\s*BLOCK)?\s*{_DASH}")
_PEM = re.compile(rf"{_PEM_BEGIN.pattern}.*?(?:{_PEM_END.pattern}|\Z)", re.S)
# 스킴·구분자에 OCR 혼동을 허용한다: o↔0, l↔1↔I, s↔5, ://가 ;// 또는 :/ 로 읽히는 경우. 홀드아웃 미탐 13~15건이 전부
# "노이즈 3%가 scheme://를 깨서 정규식 실패"였다(ablation의 connection_string/other). 사용자명·비밀번호·호스트 구조는 그대로 요구한다.
_CONN = re.compile(
    r"\b(?:p[o0]stgres(?:q[l1I])?|mysq[l1I]|mariadb|m[o0]ng[o0]db(?:\+srv)?|redis{1,2}|redi[s5]{1,2}|amqp[s5]?|m[s5]{2}q[l1I]|"
    r"[s5]q[l1I]server|jdbc:[a-z0-9]+)"
    r"[:;]/{1,2}[^\s:;/@\"']+[:;][^\s@\"']+@[^\s\"'<>]+", re.I)


def pem_ranges(text: str) -> list[tuple[int, int]]:
    """BEGIN ~ END(없으면 끝까지) 구간. Stage 2가 private_key 예측을 '블록 안'인지로 검증할 때 쓴다."""
    return [(m.start(), m.end()) for m in _PEM.finditer(text)]


def find_structural(text: str, block: int = 0) -> list[Span]:
    """gitleaks가 부분만 잡는 다중 라인 PEM과 자격증명 포함 접속 문자열을 통째로 잡는다."""
    spans = [Span(block=block, start=m.start(), end=m.end(), type="private_key",
                  confidence=0.97, source="rule", rule_id="pem-block") for m in _PEM.finditer(text)]
    spans += [Span(block=block, start=m.start(), end=m.end(), type="connection_string",
                   confidence=0.9, source="rule", rule_id="conn-string") for m in _CONN.finditer(text)]
    return spans


def find_pem_across_blocks(texts: list[str]) -> list[Span]:
    """OCR이 PEM 헤더·본문·푸터를 서로 다른 블록으로 쪼갠 경우: BEGIN이 열린 뒤 END까지의 블록을 통째로 잡는다."""
    spans: list[Span] = []
    opened_at: int | None = None
    for i, text in enumerate(texts):
        if opened_at is None:
            m = _PEM_BEGIN.search(text)
            if m and not _PEM_END.search(text, m.end()):
                opened_at = i
            continue  # BEGIN이 있는 블록 자체는 find_structural이 \Z까지 잡는다
        end = _PEM_END.search(text)
        stop = end.end() if end else len(text)
        if stop:
            spans.append(Span(block=i, start=0, end=stop, type="private_key", confidence=0.9,
                              source="rule", rule_id="pem-block"))
        if end or i - opened_at >= 8:  # 푸터를 못 찾아도 무한정 번지지 않게
            opened_at = None
    return spans


def stage0(text: str, block: int = 0, use_entropy: bool = False, use_struct: bool = False) -> list[Span]:
    """use_struct: 구조 기반 후보 생성기(강화판). 충실판 베이스라인 행에는 섞지 않는다."""
    spans = find_gitleaks(text, block) + find_structural(text, block) + find_korean_identifiers(text, block)
    if use_entropy:
        spans += find_high_entropy(text, block)
    if use_struct:
        spans += find_structural_candidates(text, block)
    return spans
