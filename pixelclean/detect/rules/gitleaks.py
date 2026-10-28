"""gitleaks.toml 로더. Go RE2 문법을 Python re로 옮기고, 키워드 프리필터·엔트로피·allowlist를 재현한다."""
from __future__ import annotations

import re
import warnings
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib

from pixelclean.detect.rules.entropy import shannon_entropy
from pixelclean.detect.rules.wrap import wrap_trim as _wrap_trim
from pixelclean.schema import NL, Span

DEFAULT_TOML = Path(__file__).with_name("gitleaks.toml")

_PASSWORD_HINT = re.compile(r"passw|pwd|secret[_-]?word|비밀번호|암호", re.I)


@dataclass
class Rule:
    id: str
    regex: re.Pattern
    keywords: tuple[str, ...]
    entropy: float
    secret_group: int
    type: str
    allow_regexes: list[re.Pattern] = field(default_factory=list)
    stopwords: tuple[str, ...] = ()


@dataclass
class RuleSet:
    rules: list[Rule]
    skipped: list[tuple[str, str]]  # (rule id, 사유) — 조용히 빠지는 규칙이 없도록 남긴다
    global_allow: list[re.Pattern]
    global_stopwords: frozenset[str]


_INLINE_FLAGS = re.compile(r"\(\?([imsx]+)\)")  # (?i) 같은 전역 인라인 플래그. (?i:...) 범위 플래그는 건드리지 않는다
_FLAG_BITS = {"i": re.IGNORECASE, "m": re.MULTILINE, "s": re.DOTALL, "x": re.VERBOSE}


def _compile(pattern: str) -> re.Pattern:
    # RE2의 \z(입력 끝)는 Python에서 \Z.
    pattern = pattern.replace(r"\z", r"\Z")
    # RE2는 (?i)를 패턴 중간에 둘 수 있지만 Python 3.11+는 맨 앞이 아니면 re.error다(3.10은 경고만). 전역 플래그로 끌어낸다.
    # 중간 (?i)는 RE2에서 "그 뒤부터"지만 여기서는 패턴 전체에 걸린다 — gitleaks 규칙은 접두 키워드가 대개 이미 대소문자 무관해 영향이 작다.
    flags = re.ASCII  # RE2의 \w·\d·\b는 ASCII 전용이다. 빼먹으면 \w가 한글을 먹어 시크릿이 옆 단어까지 번진다.
    for m in _INLINE_FLAGS.finditer(pattern):
        for ch in m.group(1):
            flags |= _FLAG_BITS[ch]
    pattern = _INLINE_FLAGS.sub("", pattern)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", FutureWarning)  # RE2 문자 클래스 안의 "[[" 표기
        return re.compile(pattern, flags)


def _rule_type(rule_id: str) -> str:
    if "private-key" in rule_id:
        return "private_key"
    if "password" in rule_id:
        return "password"
    # gitleaks는 장기 API 키에도 "-access-token", "-api-token" id를 붙여서 id의 "token"만으로는 구분이 안 된다.
    # 세션·위임 성격이 분명한 것만 token으로 두고 나머지는 api_key. (둘 다 마스킹 대상이라 누출에는 영향 없음)
    if any(k in rule_id for k in ("jwt", "oauth", "session", "refresh", "bearer", "-pat", "bot-token", "app-token",
                                  "user-token", "github-", "gitlab-")):
        return "token"
    return "api_key"


@lru_cache(maxsize=4)
def load_ruleset(path: Path = DEFAULT_TOML) -> RuleSet:
    cfg = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    rules, skipped = [], []
    for raw in cfg["rules"]:
        if "regex" not in raw:
            skipped.append((raw["id"], "path-only rule"))
            continue
        try:
            regex = _compile(raw["regex"])
        except re.error as e:
            skipped.append((raw["id"], f"regex: {e}"))
            continue
        allow, stop = [], []
        for al in raw.get("allowlists", []):
            # regexTarget=line/match 구분은 하지 않고 전부 매치 주변 라인에 적용한다(과소 탐지 쪽이 아니라 과대 허용 쪽 단순화).
            allow += [_compile(r) for r in al.get("regexes", [])]
            stop += al.get("stopwords", [])
        rules.append(Rule(
            id=raw["id"], regex=regex,
            keywords=tuple(k.lower() for k in raw.get("keywords", [])),
            entropy=float(raw.get("entropy", 0.0)),
            secret_group=int(raw.get("secretGroup", 0)),
            type=_rule_type(raw["id"]),
            allow_regexes=allow, stopwords=tuple(s.lower() for s in stop),
        ))
    g = cfg.get("allowlist", {})
    return RuleSet(
        rules=rules, skipped=skipped,
        global_allow=[_compile(r) for r in g.get("regexes", [])],
        global_stopwords=frozenset(s.lower() for s in g.get("stopwords", [])),
    )


def _secret_span(m: re.Match, group: int) -> tuple[int, int]:
    if group and m.group(group) is not None:
        return m.span(group)
    # gitleaks: secretGroup이 없으면 비어 있지 않은 첫 캡처 그룹, 그것도 없으면 전체 매치
    for i in range(1, (m.re.groups or 0) + 1):
        if m.group(i):
            return m.span(i)
    return m.span(0)


def _scan(text: str, rs: RuleSet) -> list[tuple[int, int, Rule]]:
    lowered = text.lower()
    hits = []
    for rule in rs.rules:
        if rule.keywords and not any(k in lowered for k in rule.keywords):
            continue
        for m in rule.regex.finditer(text):
            s, e = _secret_span(m, rule.secret_group)
            secret = text[s:e]
            if not secret or (rule.entropy and shannon_entropy(secret) < rule.entropy):
                continue
            low = secret.lower()
            if any(w in low for w in rule.stopwords) or low in rs.global_stopwords:
                continue
            line = text[text.rfind(NL, 0, s) + 1: (text.find(NL, e) if text.find(NL, e) != -1 else len(text))]
            if any(a.search(secret) for a in rs.global_allow) or any(a.search(line) for a in rule.allow_regexes):
                continue
            hits.append((s, e, rule))
    return hits


def _dewrap(text: str) -> tuple[str, list[int]]:
    """라인 경계를 지운 뷰와 뷰→원문 오프셋 표. 줄바꿈으로 잘린 JWT·키를 한 매치로 잡기 위함."""
    chars, index = [], []
    i = 0
    while i < len(text):
        if text[i] == NL:
            i += 1
            while i < len(text) and text[i] in " \t":  # 이어진 줄의 들여쓰기
                i += 1
            continue
        chars.append(text[i])
        index.append(i)
        i += 1
    return "".join(chars), index


def find_gitleaks(text: str, block: int = 0, ruleset: RuleSet | None = None) -> list[Span]:
    rs = ruleset or load_ruleset()
    found: dict[tuple[int, int], Rule] = {}
    for s, e, rule in _scan(text, rs):
        # 같은 구간이면 generic-api-key보다 공급자 전용 규칙을 남긴다 (타입·신뢰도가 더 정확하다)
        if (s, e) not in found or found[(s, e)].id == "generic-api-key":
            found[(s, e)] = rule
    if NL in text:
        flat, index = _dewrap(text)
        for s, e, rule in _scan(flat, rs):
            os_, oe = index[s], index[e - 1] + 1
            # 라인을 실제로 가로지른 매치만 추가. generic 규칙은 형식 제약이 없어 다음 줄의 무관한 단어까지 삼킨다 → 제외
            if NL in text[os_:oe] and rule.id != "generic-api-key":
                oe = _wrap_trim(text, os_, oe)
                if NL in text[os_:oe]:
                    found.setdefault((os_, oe), rule)
    spans = []
    for (s, e), rule in found.items():
        typ = rule.type
        if rule.id == "generic-api-key" and _PASSWORD_HINT.search(text[max(0, s - 40):s]):
            typ = "password"
        spans.append(Span(block=block, start=s, end=e, type=typ,
                          confidence=0.75 if rule.id == "generic-api-key" else 0.95,
                          source="rule", rule_id=rule.id))
    return spans
