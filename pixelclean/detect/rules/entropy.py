"""Shannon 엔트로피와 고엔트로피 토큰 후보 탐지 (ablation의 rules+entropy 행)."""
from __future__ import annotations

import math
import re
from collections import Counter

from pixelclean.schema import NL, Span

# "="는 base64 패딩으로만 허용한다 — 중간에 허용하면 KEY=value 전체가 한 토큰이 된다
_TOKEN = re.compile(r"[A-Za-z0-9+/_\-.~]{16,}={0,2}")
_HEX = re.compile(r"^(?:0x)?[0-9a-fA-F]+$")
_UUID = re.compile(r"^[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$")
_SECRET_CONTEXT = re.compile(
    r"key|secret|token|passw|pwd|auth|bearer|credential|api|비밀번호|암호|토큰|인증", re.I)


def shannon_entropy(s: str) -> float:
    if not s:
        return 0.0
    n = len(s)
    return -sum(c / n * math.log2(c / n) for c in Counter(s).values())


def char_classes(s: str) -> int:
    return sum(bool(re.search(p, s)) for p in (r"[a-z]", r"[A-Z]", r"[0-9]", r"[^A-Za-z0-9]"))


def looks_like_hash_or_id(s: str) -> bool:
    return bool(_UUID.match(s)) or (bool(_HEX.match(s)) and len(s.removeprefix("0x")) in (32, 40, 64))


def find_high_entropy(text: str, block: int = 0, min_entropy: float = 3.5) -> list[Span]:
    spans = []
    for m in _TOKEN.finditer(text):
        tok = m.group().strip(".-_=~")
        if len(tok) < 16:
            continue
        s = m.start() + m.group().find(tok)
        e = s + len(tok)
        ent = shannon_entropy(tok)
        is_hex = bool(_HEX.match(tok))
        # hex는 알파벳이 16자라 상한이 4.0 — 같은 임계값을 쓰면 전부 떨어진다
        if ent < (3.0 if is_hex else min_entropy):
            continue
        if not is_hex and char_classes(tok) < 2:
            continue
        segments = [seg for seg in tok.split("/") if seg]
        if tok.count("/") >= 2 and all(len(seg) <= 12 for seg in segments):  # URL·파일 경로
            continue
        context = text[max(text.rfind(NL, 0, s) + 1, s - 48):s]  # 같은 라인 안의 문맥만
        if looks_like_hash_or_id(tok) and not _SECRET_CONTEXT.search(context):
            typ, conf = "hash_or_id", 0.6
        else:
            typ, conf = "api_key", min(0.9, 0.35 + ent / 10)
        spans.append(Span(block=block, start=s, end=e, type=typ, confidence=conf,
                          source="rule", rule_id="entropy"))
    return spans
