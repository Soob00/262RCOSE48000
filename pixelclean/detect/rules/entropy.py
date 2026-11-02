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
_FILE_EXT = re.compile(r"\.(?:json|html?|js|mjs|ts|tsx|css|png|jpe?g|gif|svg|md|txt|ya?ml|xml|py|go|rs|java|php|rb|sh|"
                       r"log|csv|lock|toml|ini|conf|cfg|env|pdf|zip|gz|tar|whl)$", re.I)
# 대소문자 구분: npm `sha512-`, go.sum `h1:`(OCR `hl:`), docker `sha256:`. SSH 키 지문 `SHA256:`(대문자)은 정책상 가리므로 제외
_HASH_BEFORE = re.compile(r"(?:sha(?:1|224|256|384|512)-|h[1lI]:|sha256:|md5[:-]|blake2b-)[^A-Za-z0-9\s]{0,3}\s*$")   # OCR 잡음 `sha512-?-` (v3.6)
# v3.2 (2026-10-27 잠금 테스트 뒤): 한 줄짜리 npm integrity `sha512-…==`(토큰 안에 접두어), 쿠버네티스 파드·레플리카셋 이름
_HASH_IN_TOKEN = re.compile(r"^(?:sha(?:1|224|256|384|512)-|h[1lI]:)[^A-Za-z0-9+/]{0,3}[A-Za-z0-9+/]{20,}")   # OCR 잡음 `sha512-?-…` (v3.5)
_K8S_NAME = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*-[0-9a-f]{8,10}(?:-[a-z0-9]{5})?$")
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
        # 파일 경로·주소창 URL 꼬리(`8765/2/settings.json`, 실화면 dev 브라우저 주소창 오탐) — 확장자로 끝나는 경로
        if "/" in tok and _FILE_EXT.search(tok):
            continue
        if re.fullmatch(r"[a-z]+(?:[./_~-][a-z]+)+", tok):   # `pypi.internal/simple` — 숫자·대문자 없는 단어·경로
            continue
        if tok.isdigit():   # 숫자만으로 된 긴 정수(시드·ID·타임스탬프)는 키가 아니다 — 카드·계좌는 개인정보 규칙이 맡는다
            continue
        context = text[max(text.rfind(NL, 0, s) + 1, s - 48):s]  # 같은 라인 안의 문맥만
        # 해시 접두어가 바로 앞(같은 줄 또는 윗줄 끝)에 있으면 무결성 해시다: npm `sha512-`↵`…==`, go.sum `h1:`(OCR `hl:`)
        prev = text[max(0, text.rfind(NL, 0, max(0, text.rfind(NL, 0, s))) + 1):s][-24:]
        # OCR이 해시 중간에 공백을 넣은 뒤 조각(`sha512-ZDd+UTKemX…6d J9gV5upc…=`, v2 dev terminal_041)도 해시
        split_hash = re.search(r"(?:sha(?:1|224|256|384|512)-|h[1lI]:)[A-Za-z0-9+/]{4,} $", context)
        if _HASH_BEFORE.search(context) or _HASH_BEFORE.search(prev) or _HASH_IN_TOKEN.match(tok) or _K8S_NAME.match(tok) \
                or split_hash:
            spans.append(Span(block=block, start=s, end=e, type="hash_or_id", confidence=0.9, source="rule",
                              rule_id="entropy"))
            continue
        if looks_like_hash_or_id(tok) and not _SECRET_CONTEXT.search(context):
            typ, conf = "hash_or_id", 0.6
        else:
            typ, conf = "api_key", min(0.9, 0.35 + ent / 10)
        spans.append(Span(block=block, start=s, end=e, type=typ, confidence=conf,
                          source="rule", rule_id="entropy"))
    return spans
