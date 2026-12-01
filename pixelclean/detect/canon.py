"""OCR 구분자 잡음을 되돌린 '다시 읽기' 뷰 (rules-v3.9, 2026-11-30 레드팀 미탐 분석).

OCR은 구분자를 체계적으로 틀린다. 지금까지는 규칙(정규식)마다 관용을 덧댔다(`_CONN`의 `\\s?`, 공급자 키의 `_SEP` …) —
새 규칙마다 또 덧대야 했다. 여기서는 잡음 종류마다 한 번만 되돌린 뷰를 만들고, pipeline.detect가 원문과 이 뷰 둘 다에서
후보를 뽑아 합친다(합집합 — 원문에서 잡히던 것은 그대로).

되돌리는 잡음 (같은 줄 안만 — 줄바꿈은 건드리지 않아 줄 위치·줄바꿈 잇기가 그대로 유효하다):
  1. URL 구분자 옆 공백 1개 `postgres: //app: pw@db. internal`  → `postgres://app:pw@db.internal`   (2개 이상은 표·라벨 칸이라 둔다)
  2. 키 이름의 `_`→공백  `CLIENT SECRET=`                   → `CLIENT_SECRET=`
  3. 키 뒤 `=`→`-`       `DB_PASSWORD-admin`, `?token-…`      → `DB_PASSWORD=admin`, `?token=…`
  4. 구분자 누락          `smtp_passwordRiverStone731_`        → `smtp_password=RiverStone731_`
  5. 공백이 올 수 없는 자리의 공백 — URL 사용자 정보 `//app:Wq7 Lm2x@`, .env 따옴표 없는 값 `DB_PASSWORD=ab cd`
  6. 스킴 뒤 `//` 누락    `postgres:app:pw@db`                 → `postgres://app:pw@db`
  7. 구분자 뒤 끼인 글자  `"X-Api-Key":P"f5c4…"`              → `"X-Api-Key":"f5c4…"`
3·4는 키워드 사전(structural.match_keyword)과 값 모양으로만 바꾼다 — `api-key-rotation`, `--password-stdin`, `passwordReset(`은 그대로.

반환 (뷰, idx): idx[i] = 뷰 i번째 글자의 원문 위치(끼워 넣은 글자는 다음 원문 글자 위치), idx[len(뷰)] = len(원문).
"""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Callable, Optional

from pixelclean.detect.rules.structural import _classes, _codeish, _is_strong_kw, _pw_shape, _strong_pw, _value_piece
from pixelclean.detect.rules.structural import match_keyword as _match_keyword

match_keyword = lru_cache(maxsize=4096)(_match_keyword)   # 퍼지 편집거리라 비싸다 — 같은 토큰이 반복된다

_Step = tuple[re.Pattern, Callable[[re.Match, str], Optional[str]]]

# 1. URL 구분자 옆 공백: `: / @` 바로 앞·뒤의 공백 하나, 호스트 `.` 뒤 공백 하나(`db. internal`).
#    `=` 옆 공백은 잡음이 아니라 신호다 — 코드 할당 `password = username`과 .env `PASSWORD=admin`을 가른다(룰북 D2)
_SPACE = re.compile(r"(?<=[:/@])[ \t](?=[^\s])|(?<=[^\s])[ \t](?=[:/@])|(?<=[A-Za-z0-9]\.)[ \t](?=[a-z])"
                    r"|(?<=[A-Za-z0-9])[ \t](?=\.[ \t]?[a-z])|(?<=[A-Za-z0-9][ \t]\.)[ \t](?=[a-z])")   # `db . internal`
# 2. 대문자 키 두 조각 사이 공백 + 바로 뒤 구분자
_KEY_SPACE = re.compile(r"(?<=[A-Z0-9])[ \t](?=[A-Z][A-Z0-9_]*[ \t]?[=:\-–—][ \t]?[A-Za-z0-9\"'])")   # PEM 표식 `PRIVATE KEY-----`은 아니다
# 3. 키 뒤 대시 구분자 (앞뒤 공백 하나씩까지)
_DASH = re.compile(r"[ \t]?[-–—][ \t]?(?=[^\s\-–—])")
# 4. 소문자로 끝난 키 바로 뒤 대문자·숫자로 시작하는 값
_GLUE = re.compile(r"(?<=[a-z])(?=[A-Z0-9])")
# 5. 구문상 공백이 올 수 없는 자리의 공백: URL 사용자 정보 `//app:Wq7 Lm2x…@`, .env의 따옴표 없는 값 `DB_PASSWORD=-Kq7m Wn4x…`
_INNER = re.compile(r"[ \t]")
_USERINFO_LEFT = re.compile(r":/{1,2}[^\s/@:]*:[^\s@/]*(?:[ \t][^\s@/]+){0,2}$")   # `:/`도 — OCR이 '/' 하나를 빠뜨린다(_CONN과 같다)
_USERINFO_RIGHT = re.compile(r"[^\s@/]+(?:[ \t][^\s@/]+){0,2}@[A-Za-z0-9]")
_ENV_LINE = re.compile(r"[ \t]*(?:export[ \t]+)?([A-Z][A-Z0-9_]*)=([^\s\"'#][^\s#]*(?:[ \t][^\s#가-힣]+){1,3})[ \t]*")
# 7. 구분자와 여는 따옴표 사이에 끼인 글자 하나 `"X-Api-Key":P"…"` — OCR이 빈칸·따옴표 테두리를 글자로 읽었다.
#    Python 문자열 접두어(`= f"…"`, `b"…"`)도 지워지지만 뷰에서는 같은 리터럴이라 상관없다
_STRAY = re.compile(r"(?<=[:=])[ \t]?[A-Za-z][ \t]?(?=[\"'])")
# 6. 스킴 뒤 `//` 누락 `postgres:app:비번@host` — '사용자:비번@호스트'가 바로 이어질 때만
_NO_SLASH = re.compile(r"(?<=[A-Za-z0-9]:)(?=[^\s/:@]{1,40}:[^\s@/]{3,}@[A-Za-z0-9])")
_KEY_LEFT = re.compile(r"(?:^|(?<=[\s\"'`({\[,;?&]))[A-Za-z][\w.\-]*$")   # 구분자 바로 왼쪽의 키 토큰 (경로 `/secret-…`은 아니다)
_VAL = re.compile(r"[^\s\"'`,;&#]+")


def _key_space(m: re.Match, s: str) -> Optional[str]:
    left = re.search(r"[A-Z][A-Z0-9]*$", s[max(0, m.start() - 40):m.start()])
    right = re.match(r"[A-Z][A-Z0-9_]*", s[m.end():])
    return "_" if left and right and match_keyword(f"{left.group()}_{right.group()}") else None


def _key_left(s: str, end: int) -> Optional[re.Match]:
    return _KEY_LEFT.search(s, max(0, end - 64), end)


def _dash(m: re.Match, s: str) -> Optional[str]:
    val = _VAL.match(s, m.end())
    key = _key_left(s, m.start()) if val else None
    if not key:
        return None
    k, v = key.group(), val.group()
    if len(v) < 4 or not re.search(r"[A-Za-z0-9]", v) or not match_keyword(k):
        return None   # 값에 글자·숫자가 없으면 값이 아니다 — PEM 꼬리줄 `PRIVATE KEY-...-`
    in_url = key.start() > 0 and s[key.start() - 1] in "?&"
    env_key = re.fullmatch(r"[A-Z][A-Z0-9_]*", k) is not None   # 환경변수 이름엔 '-'가 없다 → 약한 값(`admin`)도 (룰북 D2)
    if not (_is_strong_kw(k) or in_url or env_key) or _codeish(v):
        return None
    # 환경변수 키가 아니면 값에 숫자가 있어야 한다 — 케밥 이름 `E-Business-Key-Account-Manager*in`은 아니다
    if env_key and len(v) >= 4 or re.search(r"\d", v) and (_pw_shape(v) or len(v) >= 16 and _classes(v) >= 2):
        return "="
    return None


def _glue(m: re.Match, s: str) -> Optional[str]:
    # 식별자 `passwordReset`·`tokenV2(`는 아니다: 값이 숫자 + (기호 또는 대소문자 섞임)인 비밀번호 모양이어야 한다 (값부터 본다 — 싸다)
    # 키는 분명한 것만(`smtp_password` 같은 복합어·6자 이상) — `authId: …`의 `auth`는 아니다. 값에 `:`·`=`가 있으면 다음 키다
    val = _VAL.match(s, m.start())
    if not val or len(val.group()) < 6 or re.search(r"[:=]", val.group()) or not _strong_pw(val.group()):
        return None
    if re.search(r"[()\[\]{}]", val.group()) or re.fullmatch(r"\d+\.[A-Za-z_][\w.]*", val.group()):
        return None   # 숫자로 끝난 식별자의 호출·속성 `parse_token68(header`, `pass2.graph_outputs` (시크릿 없는 코드 2만 조각, 병합 v3.13)
    key = _key_left(s, m.start())
    return "=" if key and _is_strong_kw(key.group()) and match_keyword(key.group()) else None


def _inner_space(m: re.Match, s: str) -> Optional[str]:
    p = m.start()
    if _USERINFO_LEFT.search(s, max(0, p - 120), p) and _USERINFO_RIGHT.match(s, p + 1):
        # 공백 양옆 가운데 하나는 값 조각이어야 한다 — `redis://cache: see admin@example.com`의 `see admin`은 문장이다 (병합 v3.13)
        before = re.search(r"[^\s:/@]*$", s[:p]).group()
        after = re.match(r"[^\s@/]*", s[p + 1:]).group()
        return "" if _value_piece(before) or _value_piece(after) else None
    ls = s.rfind("\n", 0, p) + 1
    le = s.find("\n", p)
    env = _ENV_LINE.fullmatch(s, ls, len(s) if le == -1 else le)
    if not (env and env.start(2) < p and match_keyword(env.group(1))):   # fullmatch(pos) 그룹 위치는 절대 위치
        return None
    # 공백 뒤가 값의 조각일 때만 — `PGPASSWORD=abc123 psql -h db.internal`의 `psql`은 명령이다(값 조각 = 숫자가 있거나 대소문자가 섞임).
    # 앞에서부터 이어진 조각까지만 붙인다 (병합 v3.13: 뷰가 명령까지 한 값으로 붙여 줄 전체가 가려졌다)
    pieces = re.split(r"[ \t]", s[env.start(2):env.end(2)])
    upto = len(re.findall(r"[ \t]", s[env.start(2):p + 1]))
    return "" if all(_value_piece(x) for x in pieces[1:upto + 1]) else None


def _no_slash(m: re.Match, s: str) -> Optional[str]:
    return "//" if re.search(r"(?<![A-Za-z0-9])[A-Za-z][A-Za-z0-9+.\-]{2,15}:$", s[max(0, m.start() - 20):m.start()]) else None


_SCHEME_END = re.compile(r"(?<![A-Za-z0-9])[A-Za-z][A-Za-z0-9+.\-]{1,15}:$")
_URL_DONE = re.compile(r"@[^\s@/]+:\d{2,5}/")
_HOST_PORT = re.compile(r"//(?:(?:[A-Za-z0-9\-]+\.)+[A-Za-z0-9\-]+|localhost):\d{2,5}$")
_USER_COLON = re.compile(r":/{1,2}[^\s/@:]*:$")
_IN_URL = re.compile(r"(?<![A-Za-z0-9])[A-Za-z][A-Za-z0-9+.\-]{1,15}:[ \t]?/(?:[ \t]?/)?[^\s]*(?:[ \t][^\s]+){0,6}$")


def _space(m: re.Match, s: str) -> Optional[str]:
    """URL 안의 공백만 지운다: 스킴과 `//` 사이(`postgres: //`), 또는 `scheme://` 뒤 여섯 조각 안. 코드의 `key: str)`,
    `# pass 1: count`는 아니다 (URL 밖에서 지우면 `1:count` 같은 비밀번호 모양 조각이 생겼다 — 시크릿 없는 코드 3,000파일 점검)."""
    left = s[max(0, m.start() - 160):m.start()]
    if _IN_URL.search(left):
        # 문장을 URL로 붙이지 않게 하는 가드 셋 — 규칙 쪽 공백 관용(_CONN_SPACED·_CONN_URL, v3.10~v3.12)과 같은 조건이다 (병합 v3.13)
        if _URL_DONE.search(left):
            return None   # 포트·경로까지 끝난 URL 뒤의 문장: `…@store-1:27017/tickets : 30 replicas`
        if s[m.end():m.end() + 1] == "@" and _HOST_PORT.search(left):
            return None   # 호스트:포트 뒤의 멘션: `https://example.com:8080 @alice`
        if _USER_COLON.search(left):
            # 사용자명 쌍점 뒤 공백은 뒤 조각이 값일 때만: `@`까지 붙어 있거나(`pw@db`) 6자 이상이거나 값 조각(`Wq7`) —
            # `redis://cache: see admin@example.com for access`의 `see`는 문장이다
            piece = re.match(r"[^\s\"']*", s[m.end():]).group()
            if not ("@" in piece or len(piece) >= 6 or _value_piece(piece)):
                return None
        return ""
    return "" if _SCHEME_END.search(left) and s[m.end():m.end() + 1] == "/" else None


_STEPS: list[_Step] = [(_KEY_SPACE, _key_space), (_SPACE, _space), (_DASH, _dash), (_GLUE, _glue),
                       (_INNER, _inner_space), (_NO_SLASH, _no_slash), (_STRAY, lambda m, s: "")]


def ocr_canonical(text: str) -> tuple[str, list[int]]:
    chars = [(c, i) for i, c in enumerate(text)]
    for rx, fn in _STEPS:
        s = "".join(c for c, _ in chars)
        out, last, changed = [], 0, False
        for m in rx.finditer(s):
            rep = fn(m, s)
            if rep is None:
                continue
            at = chars[m.start()][1] if m.start() < len(chars) else len(text)
            out += chars[last:m.start()] + [(c, at) for c in rep]
            last, changed = m.end(), True
        if changed:
            chars = out + chars[last:]
    return "".join(c for c, _ in chars), [i for _, i in chars] + [len(text)]


def to_raw(start: int, end: int, idx: list[int]) -> tuple[int, int]:
    """뷰의 [start, end) → 원문 구간."""
    if end <= start:
        return idx[start], idx[start]
    return idx[start], idx[end - 1] + 1
