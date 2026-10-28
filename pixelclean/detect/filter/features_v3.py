"""Stage 2 피처 v3: v2(36개) + 후보를 낸 규칙 계열 + 값 모양 + 문맥 단어 + 윗줄 키워드.

v2와의 차이 (2026-10-27):
- **규칙 계열**: 같은 값이라도 어느 자리에서 나왔는지(공급자 규칙·엔트로피·할당·레이아웃 …)에 따라 진짜일 확률이 다르다.
  v2는 이걸 몰라서 자리 증거가 강한 후보를 값 모양만 보고 해시로 뒤집었고, 그 구멍을 면제 경로로 막아 왔다.
- **값 모양**: npm integrity(`sha512-…==`)·go.sum(`h1:…=`)·docker digest(`sha256:…`)·UUID·JWT·공급자 접두어·코드 식(`self.password`,
  `os.environ[...]`)·경로·버전. 실화면 음성 화면 박스의 대부분이 integrity·h1 해시였다(10-25 v2 평가셋).
- **문맥 단어**: 같은 줄 앞 + 윗줄에서 해시·ID 단어(commit, digest, integrity, checksum …), 예시 단어(example, e.g., dummy …),
  환경변수 참조(os.environ, process.env, ${ …).
- **윗줄 키워드**: 같은 블록의 바로 윗줄에 키워드만 있는 경우(폼 라벨 위·YAML 상위 키).

텍스트만 보는 순수 함수. rule_id는 파이프라인이 넘겨준다(학습 때는 후보 생성기가 낸 rule_id, 없으면 "").
"""
from __future__ import annotations

import re

from pixelclean.detect.filter.features import FEATURE_NAMES as V2_NAMES
from pixelclean.detect.filter.features import extract as extract_v2
from pixelclean.detect.rules.structural import KO_KEYWORDS, _codeish, _pw_shape, _strong_pw, match_keyword
from pixelclean.schema import NL

RULE_FAMILIES = ("provider", "generic", "entropy", "assign", "label", "space", "flag", "header", "url", "korean",
                 "pair", "layout", "conn_pem", "other")


def rule_family(rule_id: str | None) -> str:
    r = rule_id or ""
    if not r:
        return "other"
    if r in ("conn-string", "conn-wrap", "pem-block") or "private-key" in r:
        return "conn_pem"
    if r == "entropy":
        return "entropy"
    if r == "generic-api-key":
        return "generic"
    if r.startswith(("layout-", "ctx-")):
        return "layout"
    if r.startswith("struct-"):
        slot = r[7:]
        return {"assign": "assign", "label": "label", "space": "space", "flag": "flag", "header": "header",
                "url": "url", "korean": "korean", "pair": "pair", "pgpass": "pair", "sql": "pair", "repl": "assign"}.get(slot, "other")
    if r in ("email", "phone", "rrn", "card", "account", "biz") or r.startswith("kr-"):
        return "other"
    return "provider"   # 그 밖의 gitleaks 규칙 id


_PROVIDER = re.compile(r"^(?:AKIA|ASIA|AIza|ghp_|gho_|ghs_|ghu_|github_pat_|glpat-|xox[abposr]-|sk_live_|rk_live_|pk_live_|"
                       r"sk-proj-|sk-ant-|sk-|SG\.|npm_|ya29\.|eyJ|AC[0-9a-f]{32}|SK[0-9a-f]{32}|key-[0-9a-f]{32}|shpat_|"
                       r"dop_v1_|hf_|pypi-|glsa_|ATBB|xapp-)")
_HASH_PREFIX = re.compile(r"^(?:sha(?:1|224|256|384|512)[-:]|h[1lI]:|md5[-:]|sha256~|blake2b[-:]|W/\")", re.I)
_UUID = re.compile(r"^[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$")
_JWT = re.compile(r"^eyJ[\w-]+\.[\w-]+\.[\w-]*$")
_VERSION = re.compile(r"^v?\d+(?:\.\d+){1,3}(?:[-+][\w.]+)?$")
_PATH = re.compile(r"^(?:[/~]|\.{1,2}/|[A-Za-z]:\\)|\.(?:json|html?|js|ts|css|png|jpe?g|svg|md|txt|ya?ml|xml|py|go|rs|"
                   r"java|php|rb|sh|log|csv|lock|toml|ini|conf|pem|key|crt|env)$", re.I)
_URL = re.compile(r"://|^www\.|^[\w-]+(?:\.[\w-]+)+(?::\d+)?/")
_ID_WORDS = re.compile(r"commit|\bsha\b|sha\d|hash|digest|integrity|checksum|etag|uuid|guid|request[_\s-]?id|trace|span[_\s-]?id|"
                       r"build|version|fingerprint|revision|\brev\b|object[_\s-]?id|message[_\s-]?id|container|image|"
                       r"resolved|tarball|\bmd5\b|nonce|correlation|커밋|해시|빌드", re.I)
_EXAMPLE_WORDS = re.compile(r"example|e\.g\.|sample|dummy|fake|placeholder|\bdemo\b|\bmock|your[_\s-]|replace|redact|"
                            r"예시|샘플|예제|가짜|테스트용", re.I)
_ENVREF = re.compile(r"os\.environ|process\.env|getenv|\$\{|\$env:|secrets\.|vault:|ENV\[|System\.getenv|config\.get", re.I)
_PUBLIC_WORDS = re.compile(r"public|publishable|client[_\s-]?id|app[_\s-]?id|project[_\s-]?id|tenant|account[_\s-]?id|"
                           r"bucket|region|org(?:anization)?[_\s-]?id|user[_\s-]?id|\bid\b", re.I)
_LINE_KW = re.compile(r"[A-Za-z][A-Za-z0-9_\-]*|[가-힣]{1,8}")

FEATURE_NAMES = [
    *V2_NAMES,
    *(f"rule_{f}" for f in RULE_FAMILIES),
    "provider_prefix", "hash_prefix", "b64_padded", "is_uuid", "is_jwt", "url_like", "path_like", "version_like",
    "code_expr", "pw_shape", "strong_pw", "has_space", "n_digit_runs",
    "ctx_id_word", "ctx_example_word", "ctx_envref", "ctx_public_word", "dist_id_word",
    "prev_kw_password", "prev_kw_token", "prev_kw_api_key", "prev_line_label_only",
    "cand_is_whole_line", "line_start_offset", "quoted_both", "next_char_class",
    # 단어다움 (2026-10-27 v3.1): 코드 식별자(`test_map_coordinates03`, `PydanticDeprecatedSince20`)와 무작위 키를 가른다
    "n_segments", "mean_alpha_seg_len", "frac_pronounceable", "max_consonant_run", "case_switch_rate",
    "digits_only_at_end", "frac_upper_in_alpha",
]

_SEG = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+")
_VOWELS = set("aeiouy")


def _wordlike(cand: str) -> list[float]:
    segs = _SEG.findall(cand)
    alpha = [g for g in segs if g.isalpha()]
    letters = "".join(alpha)
    pron = 0
    for g in alpha:
        low = g.lower()
        v = sum(c in _VOWELS for c in low) / len(low)
        run = max((len(r) for r in re.findall(r"[^aeiouy]+", low)), default=0)
        if len(low) >= 3 and 0.2 <= v <= 0.7 and run <= 3:
            pron += len(low)
    runs = [len(r) for r in re.findall(r"[^aeiouy\d\W_]+", cand.lower())]
    switches = sum(1 for a, b in zip(cand, cand[1:]) if a.isalpha() and b.isalpha() and a.islower() != b.islower())
    digit_pos = [i for i, c in enumerate(cand) if c.isdigit()]
    return [float(len(segs)), (len(letters) / len(alpha)) if alpha else 0.0, pron / max(1, len(letters)),
            float(max(runs, default=0)), switches / max(1, len(letters)),
            float(bool(digit_pos) and cand.rstrip("!@#$%^&*.,;:'\"")[-1:].isdigit()
                  and all(c.isdigit() for c in cand[digit_pos[0]:].rstrip("!@#$%^&*.,;:'\""))),
            sum(c.isupper() for c in letters) / max(1, len(letters))]


def _line_bounds(text: str, start: int) -> tuple[int, int]:
    a = text.rfind(NL, 0, start) + 1
    b = text.find(NL, start)
    return a, (len(text) if b == -1 else b)


def _kw_types(s: str) -> set[str]:
    out = set()
    for m in _LINE_KW.finditer(s):
        w = m.group()
        t = match_keyword(w) if w.isascii() else next((t for k, t in KO_KEYWORDS.items() if k in w and k != "키"), None)
        if t:
            out.add(t)
    return out


def extract(text: str, start: int, end: int, rule_id: str | None = None) -> list[float]:
    base = extract_v2(text, start, end)
    cand = text[start:end]
    a, b = _line_bounds(text, start)
    before_line = text[a:start]
    prev_a = text.rfind(NL, 0, max(0, a - 1)) + 1 if a > 0 else a
    prev_line = text[prev_a:a - 1] if a > 0 else ""
    ctx = (prev_line + " " + before_line)[-160:]
    fam = rule_family(rule_id)
    stripped = cand.strip("\"'`")
    m_id = None
    for m_id in _ID_WORDS.finditer(before_line[-64:]):
        pass
    prev_types = _kw_types(prev_line) if prev_line else set()
    prev_label_only = float(bool(prev_line.strip()) and len(prev_line.split()) <= 5
                            and not re.search(r"[=]|:\s*\S", prev_line.strip().rstrip(":")) and bool(prev_types))
    nxt = text[end:end + 1]
    return [
        *base,
        *(float(fam == f) for f in RULE_FAMILIES),
        float(bool(_PROVIDER.match(stripped))), float(bool(_HASH_PREFIX.match(stripped))),
        float(bool(re.search(r"[A-Za-z0-9+/]={1,2}$", stripped))), float(bool(_UUID.match(stripped))),
        float(bool(_JWT.match(stripped))), float(bool(_URL.search(stripped))), float(bool(_PATH.search(stripped))),
        float(bool(_VERSION.match(stripped))), float(_codeish(stripped)), float(_pw_shape(stripped)),
        float(_strong_pw(stripped)), float(" " in cand), float(len(re.findall(r"\d+", cand))),
        float(bool(_ID_WORDS.search(ctx))), float(bool(_EXAMPLE_WORDS.search(ctx))), float(bool(_ENVREF.search(ctx))),
        float(bool(_PUBLIC_WORDS.search(before_line[-48:]))),
        float(len(before_line[-64:]) - m_id.end()) if m_id else 100.0,
        float("password" in prev_types), float("token" in prev_types), float("api_key" in prev_types), prev_label_only,
        float(text[a:b].strip() == cand.strip()), float(min(start - a, 100)),
        float(start > 0 and text[start - 1:start] in "\"'`" and nxt in ("\"", "'", "`")),
        0.0 if not nxt else (1.0 if nxt in " \t" else (2.0 if nxt in "\"'`" else (3.0 if nxt in ",;)}]" else
                                                                                    (4.0 if nxt == NL else 5.0)))),
        *_wordlike(stripped),
    ]
