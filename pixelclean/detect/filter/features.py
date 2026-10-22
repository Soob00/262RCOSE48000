"""Stage 2 피처: (후보 문자열, 문맥) → 수치 벡터. 텍스트만 보는 순수 함수."""
from __future__ import annotations

import math
import re

from pixelclean.detect.rules.entropy import char_classes, looks_like_hash_or_id, shannon_entropy
from pixelclean.detect.rules.structural import KO_KEYWORDS, match_keyword, slot_of
from pixelclean.schema import NL

# "pass" 단독은 bypass·compass에 걸려서 넣지 않는다 — DB_PASS=, pass: 형태만
SECRET_KEYWORDS = ("password", "passwd", "pwd", "_pass", "pass=", "pass:", "secret", "token", "authorization",
                   "bearer", "api_key", "apikey", "access_key", "credential", "비밀번호", "비번", "암호", "토큰", "인증키")
PII_KEYWORDS = ("계좌", "주민", "전화", "연락처", "휴대폰", "이메일", "주소", "카드", "사번", "성명", "이름",
                "phone", "email", "account", "card", "name", "address")
ID_KEYWORDS = ("commit", "sha", "hash", "uuid", "guid", "checksum", "digest", "md5", "etag", "build", "trace",
               "request_id", "request-id", "커밋", "해시")
PLACEHOLDER_WORDS = ("example", "sample", "dummy", "test", "changeme", "your", "xxxx", "placeholder", "foobar",
                     "redacted", "todo", "insert", "replace", "여기에", "예시", "샘플", "테스트")
_PLACEHOLDER_SHAPE = re.compile(r"^(?:<[^>]+>|\{\{?[^}]+\}?\}|\$\{?[A-Za-z_]+\}?|%[A-Za-z_]+%|\*{4,}|x{6,}|\.{6,})$", re.I)

# 자리(slot) 피처 — 구조 기반 후보 생성기와 같은 정의(rules/structural.py::slot_of). 값 모양만 보고 "Client Secret <hex>"를
# 해시로 뒤집던 문제를 막는다: 같은 hex라도 secret 라벨 뒤에 있으면 진짜일 확률이 다르다.
SLOTS = ("assign", "label", "flag", "header", "url", "korean", "pair", "line_start", "other")
FEATURE_NAMES = [
    "length", "entropy", "norm_entropy", "frac_digit", "frac_upper", "frac_lower", "frac_symbol", "frac_hangul",
    "n_classes", "max_run", "distinct_ratio", "is_hex", "is_hash_or_id", "placeholder_shape", "placeholder_word",
    "dict_like", "sequential", "value_equals_key", "dist_secret_kw", "dist_pii_kw", "dist_id_kw",
    "after_assignment", "quoted", "in_url",
    *(f"slot_{s}" for s in SLOTS),                      # 2026-10-11 추가 (24 → 36 피처). 이전 모델 파일과 호환되지 않는다
    "kw_password", "kw_token", "kw_api_key",            # 직전 키워드의 타입 (퍼지 매칭, OCR 오류 허용)
]


def _keyword_distance(context_before: str, keywords: tuple[str, ...]) -> float:
    """후보 직전 문맥에서 가장 가까운 키워드까지의 문자 거리. 없으면 100."""
    low = context_before.lower()
    best = 100
    for k in keywords:
        i = low.rfind(k)
        if i != -1:
            best = min(best, len(low) - (i + len(k)))
    return float(best)


def _max_run(s: str) -> int:
    best = run = 1
    for a, b in zip(s, s[1:]):
        run = run + 1 if a == b else 1
        best = max(best, run)
    return best if s else 0


def _sequential(s: str) -> bool:
    low = s.lower()
    return any(seq in low for seq in ("1234", "abcd", "qwer", "0000", "1111", "asdf"))


def extract(text: str, start: int, end: int) -> list[float]:
    cand = text[start:end]
    line_start = text.rfind(NL, 0, start) + 1
    before = text[max(line_start, start - 64):start]
    n = max(1, len(cand))
    ent = shannon_entropy(cand)
    key = re.search(r"([A-Za-z_][A-Za-z0-9_\-]*)\s*[:=]\s*[\"']?$", before)
    low = cand.lower()
    return [
        float(len(cand)), ent, ent / max(1.0, min(6.0, math.log2(n))),  # 길이가 허용하는 최대 엔트로피 대비
        sum(c.isdigit() for c in cand) / n, sum(c.isupper() for c in cand) / n,
        sum(c.islower() for c in cand) / n, sum(not c.isalnum() for c in cand) / n,
        sum("가" <= c <= "힣" for c in cand) / n,
        float(char_classes(cand)), float(_max_run(cand)), len(set(cand)) / n,
        float(bool(re.fullmatch(r"[0-9a-fA-F\-]+", cand))), float(looks_like_hash_or_id(cand)),
        float(bool(_PLACEHOLDER_SHAPE.match(cand))), float(any(w in low for w in PLACEHOLDER_WORDS)),
        float(bool(re.fullmatch(r"[a-z]+|[A-Z][a-z]+", cand))), float(_sequential(cand)),
        float(bool(key) and key.group(1).lower() in (low, low.strip("\"'"))),
        _keyword_distance(before, SECRET_KEYWORDS), _keyword_distance(before, PII_KEYWORDS),
        _keyword_distance(before, ID_KEYWORDS),
        float(bool(re.search(r"[:=]\s*[\"']?$", before))), float(bool(re.search(r"[\"'`]$", before))),
        float("://" in before[-24:] or "://" in cand),
        *_slot_features(text, start, before),
    ]


_LAST_WORD = re.compile(r"([A-Za-z][A-Za-z0-9_\-]*|[가-힣]{1,6})\W*$")


def _slot_features(text: str, start: int, before: str) -> list[float]:
    slot = slot_of(text, start)
    kw = None
    m = _LAST_WORD.search(before[-40:])
    if m:
        word = m.group(1)
        kw = match_keyword(word) or next((t for k, t in KO_KEYWORDS.items() if k in word), None)
    return [float(slot == s) for s in SLOTS] + [float(kw == "password"), float(kw == "token"), float(kw == "api_key")]
