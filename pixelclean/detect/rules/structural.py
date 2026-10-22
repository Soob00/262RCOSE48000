"""구조 기반 후보 생성기(계획서 v2의 '탐지의 주역'): 값의 *형식*이 아니라 값이 놓인 *자리*로 후보를 뽑는다.

자리(slot) 다섯 가지 — 시크릿은 거의 항상 이 중 하나에 온다:
  assign   DB_PASS=값, secret_key: 값, "apiKey": "값"
  label    Client Secret  값   (UI 표: 라벨 뒤 공백 2개 이상 또는 탭)
  flag     -p값, --password 값, --token=값
  header   Authorization: Bearer 값, X-Api-Key: 값
  url      ?token=값, https://값@github.com   (자격증명 포함 접속 문자열 전체는 rules/__init__.py의 _CONN이 잡는다)
  korean   비번 값, 임시 비밀번호는 값 입니다, 관리자 계정 admin / 값

키워드는 OCR이 글자를 틀려도 잡히게 **편집거리 1~2 퍼지 매칭**(OCR 혼동 쌍은 거리 0)으로 찾는다. 정규식 룰이 OCR 노이즈에
무너지는 지점을 받치는 게 이 모듈의 존재 이유다. 값 쪽 제약은 최소(길이·문자 종류·플레이스홀더 모양)라 무형식 비밀번호도
후보가 된다. 많이 뽑는 게 일이고, 가짜를 거르는 건 Stage 2 몫이다(합집합 원칙: 셋 중 하나만 잡아도 후보).

ablation에서는 '강화판 룰'(rules+struct)로 따로 집계하고 충실판(gitleaks+엔트로피) 행에는 섞지 않는다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from pixelclean.schema import Span

# 키워드 → 타입. 영문은 소문자·구분자 제거 형태로 비교한다(api_key, apiKey, API-KEY 전부 "apikey").
KEYWORDS: dict[str, str] = {
    "password": "password", "passwd": "password", "pwd": "password", "pw": "password", "pass": "password",
    "passphrase": "password",
    "secret": "api_key", "secretkey": "api_key", "clientsecret": "api_key", "apikey": "api_key", "key": "api_key",
    "accesskey": "api_key", "privatekey": "api_key", "credential": "api_key", "credentials": "api_key",
    "token": "token", "accesstoken": "token", "authtoken": "token", "bearer": "token", "jwt": "token",
    "auth": "token", "authorization": "token", "apitoken": "token", "sessiontoken": "token", "refreshtoken": "token",
    # MSR 2026 train에서 진짜 시크릿 앞에 자주 온 단어 (양성비율 ≥ 0.6, 2026-10-11 채굴): csrftoken 1.00, id_token 1.00,
    # passkey 1.00, master_key 1.00, secret_key_base 1.00, dockerconfigjson 0.87, signature 0.71, csrf 0.60
    "passkey": "password", "csrf": "token", "csrftoken": "token", "csrfmiddlewaretoken": "token", "idtoken": "token",
    "signature": "api_key", "sig": "api_key", "dockerconfigjson": "api_key", "secretkeybase": "api_key",
    "masterkey": "api_key", "encryptionkey": "api_key", "signingkey": "api_key",
}
KO_KEYWORDS: dict[str, str] = {
    "비밀번호": "password", "비번": "password", "암호": "password", "패스워드": "password",
    "토큰": "token", "인증키": "api_key", "시크릿": "api_key", "키": "api_key",
}
# 짧은 키워드(≤4자)는 정확히만. "key"를 퍼지로 풀면 "hey"·"ken"이 걸린다
_FUZZY_MIN_LEN = 5
# OCR 혼동 쌍은 편집거리 0으로 친다
_CONFUSION = str.maketrans({"0": "o", "1": "l", "|": "l", "5": "s", "8": "b", "2": "z", "6": "b", "9": "g", "$": "s"})

MIN_VALUE_LEN = 6
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9_\-]*")
_KO_WORD = re.compile(r"[가-힣]{1,6}")
_VALUE = re.compile(r"[^\s\"'`]+")  # 비밀번호에는 괄호·&·, 가 들어갈 수 있다 — 공백·따옴표에서만 끊는다
_SCHEME_WORDS = frozenset({"bearer", "basic", "token", "digest", "true", "false", "none", "null"})
_PLACEHOLDER = re.compile(r"^(?:<[^>]*>|\{\{?[^}]*\}?\}|\$\{?[A-Za-z_]+\}?|%[A-Za-z_]+%|\*{3,}|x{4,}|\.{3,}|_+|-+|"
                          r"your[_\-]?|example|sample|dummy|changeme|redacted|todo|insert|replace|placeholder|none|null)",
                          re.I)
_HANGUL = re.compile(r"[가-힣]")
_PARTICLE = re.compile(r"^(?:은|는|이|가|을|를|도|의|로|으로)\s*[:=]?\s*")


@dataclass(frozen=True)
class Hit:
    start: int
    end: int
    type: str
    slot: str


def _norm(word: str) -> str:
    return re.sub(r"[_\-\s]", "", word.lower())


def edit_distance(a: str, b: str, limit: int) -> int:
    """제한 거리 안의 Levenshtein. limit을 넘으면 limit+1."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        if min(cur) > limit:
            return limit + 1
        prev = cur
    return prev[-1]


def _parts(word: str) -> list[str]:
    """db_password / stripe-secret-key / clientSecret → ['db','password'] / ['stripe','secret','key'] / ['client','secret']"""
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", word)
    return [p.lower() for p in re.split(r"[_\-\s]+", spaced) if p]


def match_keyword(word: str) -> str | None:
    """단어가 시크릿 키워드(또는 OCR로 틀린 키워드)면 타입을 돌려준다."""
    n = _norm(word)
    if not n:
        return None
    if n in KEYWORDS:
        return KEYWORDS[n]
    # 복합어는 구분자·camelCase 경계가 있을 때만 끝부분을 본다 — "bypass"·"tokenizer"는 경계가 없어 안 걸린다
    parts = _parts(word)
    if len(parts) >= 2:
        for tail in ("".join(parts[-2:]), parts[-1]):
            if tail in KEYWORDS:
                return KEYWORDS[tail]
    if len(n) < _FUZZY_MIN_LEN:
        return None
    folded = n.translate(_CONFUSION)
    limit = 1 if len(n) < 8 else 2
    for k, t in KEYWORDS.items():
        if len(k) >= _FUZZY_MIN_LEN and edit_distance(folded, k.translate(_CONFUSION), limit) <= limit:
            return t
    return None


def _value_at(text: str, pos: int, url_context: bool = False) -> tuple[int, int] | None:
    m = _VALUE.match(text, pos)
    if not m:
        return None
    s, e = m.start(), m.end()
    if url_context:  # ?token=X&state=y → & 와 # 에서 끊는다
        cut = re.compile(r"[&#]").search(text, s, e)
        if cut:
            e = cut.start()
    while e > s and text[e - 1] in ",;":   # 문장·목록 구분자만 뗀다. '!', ')' 는 비밀번호의 일부일 수 있다
        e -= 1
    v = text[s:e]
    if len(v) < MIN_VALUE_LEN or _HANGUL.search(v) or _PLACEHOLDER.match(v) or v.lower() in _SCHEME_WORDS:
        return None
    classes = sum(bool(re.search(p, v)) for p in (r"[a-z]", r"[A-Z]", r"[0-9]", r"[^A-Za-z0-9]"))
    if classes < 2 and len(v) < 16:
        return None  # "administrator" 같은 사전 단어
    if re.fullmatch(r"[A-Za-z]+", v) and len(v) < 20:
        return None
    return s, e


def _after_keyword(text: str, kw_end: int) -> list[tuple[int, str]]:
    """키워드 바로 뒤에 올 수 있는 자리들: (값 시작 위치, slot)."""
    out = []
    rest = text[kw_end:kw_end + 24]
    m = re.match(r"\s*:?\s*(?:bearer|basic|token|digest)\s+", rest, re.I)   # Authorization: Bearer X — 할당보다 먼저
    if m:
        out.append((kw_end + m.end(), "header"))
    m = re.match(r"[\"'`]?\s*(?:[:=]|=>|->)\s*[\"'`]?", rest)   # 할당·헤더 ("apiKey": "값" 의 닫는 따옴표 허용)
    if m and m.end() > 0 and re.search(r"[:=>]", m.group()):
        out.append((kw_end + m.end(), "assign"))
    m = re.match(r"(?:[ \t]{2,}|\t)\s*", rest)                  # UI 라벨: 공백 2개 이상
    if m:
        out.append((kw_end + m.end(), "label"))
    return out


def find_structural_candidates(text: str, block: int = 0) -> list[Span]:
    hits: list[Hit] = []

    # 1) 영문 키워드 자리 (assign / label / header)
    for m in _WORD.finditer(text):
        typ = match_keyword(m.group())
        if not typ:
            continue
        in_url = m.start() > 0 and text[m.start() - 1] in "?&"   # ?token=X&y → 값은 & 앞까지
        for pos, slot in _after_keyword(text, m.end()):
            v = _value_at(text, pos, url_context=in_url)
            if v:
                hits.append(Hit(v[0], v[1], typ, "url" if in_url else slot))
                break

    # 2) 한국어 키워드: "비번 X", "비밀번호는 X", "임시 비밀번호: X"
    for m in _KO_WORD.finditer(text):
        word = m.group()
        for k, typ in KO_KEYWORDS.items():
            i = word.find(k)
            if i == -1 or i > 2:          # 앞에 붙는 수식은 2자까지: 임시비밀번호, 서버비번
                continue
            tail = word[i + len(k):]      # 붙어 있는 조사: 비밀번호는, 비번이
            if tail and not _PARTICLE.match(tail):
                continue
            pos = m.start() + i + len(k) + len(tail)
            pm = _PARTICLE.match(text[pos:pos + 6])
            pos += pm.end() if pm else 0
            pos += len(text[pos:]) - len(text[pos:].lstrip(" \t:="))
            v = _value_at(text, pos)
            if v:
                hits.append(Hit(v[0], v[1], typ, "korean"))
            break

    # 3) 플래그: -pX, --password X, --token=X, -P X
    for m in re.finditer(r"(?<!\S)(-[pP](?=\S)|--?(?:pass(?:word)?|pwd|token|secret|api[-_]?key|key|auth)(?:[= ]|$))", text):
        typ = "password" if re.match(r"-[pP]$|--?(?:pass|pwd)", m.group()) else \
            ("token" if "token" in m.group().lower() or "auth" in m.group().lower() else "api_key")
        v = _value_at(text, m.end())
        if v:
            hits.append(Hit(v[0], v[1], typ, "flag"))

    # 4) URL 자리: ?token=X, &api_key=X, https://X@host
    for m in re.finditer(r"[?&](?:access_?token|token|api_?key|key|secret|auth|sig(?:nature)?|password)=", text, re.I):
        v = _value_at(text, m.end(), url_context=True)
        if v:
            hits.append(Hit(v[0], v[1], "token", "url"))
    for m in re.finditer(r"https?://([A-Za-z0-9_\-]{12,})@", text):
        hits.append(Hit(m.start(1), m.end(1), "token", "url"))

    # 5) 계정/비번 쌍: "admin / X", "계정 admin / X", "id: a / pw: b"
    for m in re.finditer(r"(?:계정|account|login|credentials?|user(?:name)?|id)\s*[:=]?\s*\S{2,32}\s*/\s*", text, re.I):
        v = _value_at(text, m.end())
        if v:
            hits.append(Hit(v[0], v[1], "password", "pair"))

    # 겹치는 후보는 하나로 (앞선 것 우선)
    out: list[Span] = []
    taken: list[tuple[int, int]] = []
    for h in sorted(hits, key=lambda h: (h.start, -h.end)):
        if any(min(h.end, e) > max(h.start, s) for s, e in taken):
            continue
        taken.append((h.start, h.end))
        out.append(Span(block=block, start=h.start, end=h.end, type=h.type, confidence=0.7, source="rule",
                        rule_id=f"struct-{h.slot}"))
    return out


# ---- 미탐 분석용: 놓친 정답 스팬이 어느 자리에 있었나 ----
def slot_of(text: str, start: int) -> str:
    before = text[max(0, text.rfind("\n", 0, start) + 1):start]
    if re.search(r"://[^\s/]*$", before) or re.search(r"[?&]\w+=$", before):
        return "url"
    if re.search(r"(?:bearer|basic|token)\s+$", before, re.I):
        return "header"
    if re.search(r"(?<!\S)-[pP]$|--?\w+[= ]$", before):
        return "flag"
    if re.search(r"[:=]\s*[\"'`]?$", before):
        return "assign"
    if re.search(r"/\s*$", before):
        return "pair"
    if re.search(r"[ \t]{2,}$|\t$", before):
        return "label"
    if _HANGUL.search(before[-12:]):
        return "korean"
    if not before.strip():
        return "line_start"
    return "other"
