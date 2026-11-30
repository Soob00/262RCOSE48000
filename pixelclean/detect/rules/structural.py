"""구조 기반 후보 생성기(계획서 v2의 '탐지의 주역'): 값의 *형식*이 아니라 값이 놓인 *자리*로 후보를 뽑는다.

자리(slot) — 시크릿은 거의 항상 이 중 하나에 온다:
  assign   DB_PASS=값, secret_key: 값, "apiKey": "값", <DB_PASSWORD>값</DB_PASSWORD>
  label    Client Secret  값   (UI 표: 라벨 뒤 공백 2개 이상 또는 탭)
  space    REGISTRY_PASSWORD 값, password is 값   (OCR이 칸 사이 공백을 하나로 줄인 경우·문장. 값 모양 조건이 더 엄격)
  flag     -p값, -p'값', --password 값, --requirepass 값, docker login -p 값, redis-cli -a 값, curl -u user:값
  header   Authorization: Bearer 값, X-Api-Key: 값
  url      ?token=값, https://값@github.com, https://user:값@host   (DB 접속 문자열 전체는 rules/__init__.py의 _CONN이 잡는다)
  korean   비번 값, 임시 비밀번호는 값 입니다, 비번도 바뀌었나요? 예전 거 값 로는…
  pair     관리자 계정 admin / 값, admin/값, 계정은 admin 값
  pgpass   host:5432:*:user:값,  sql  INSERT … (…, password, …) VALUES (…, '값', …), IDENTIFIED BY '값'

2차원 자리(좌표가 있는 블록에서만, pipeline이 부른다):
  layout-right / layout-below / layout-col   라벨만 있는 줄의 오른쪽 칸 · 바로 아래 칸 · 같은 열의 아래 행들
  layout-pipe                                 터미널 `|` 표에서 머리글이 키워드인 열
  layout-colx                                 머리글 줄의 키워드 단어 x 구간 → 아래 줄들의 같은 x 값 (OCR이 열마다 블록을 나눈 표)
  ctx-neighbor                                바로 위 이웃 블록(앞 말풍선)에 사람이 쓴 비밀번호 언급이 있고 이 블록엔 뚜렷한 비밀번호 모양 값
  ctx-chat (v3.7)                             대화 줄이면 키워드 없이도 뚜렷한 비밀번호 모양 값: 한글 문장 줄의 단어,
                                              또는 단어 하나뿐인 줄인데 바로 위·아래 줄이 한글 문장(말풍선). 코드 줄에는 켜지지 않는다
  ctx-answer (v3.8)                           값 하나뿐인 줄이고 위 5줄 안에 사람이 쓴 비밀번호 언급(질문) → 소문자+숫자 값도.
                                              줄 단위라 좌우로 엇갈린 말풍선·영문 Slack에서도 돈다

키워드는 OCR이 글자를 틀려도 잡히게 **편집거리 1~2 퍼지 매칭**(OCR 혼동 쌍은 거리 0)으로 찾는다. 많이 뽑는 게 일이고,
가짜를 거르는 건 Stage 2 몫이다(합집합 원칙: 셋 중 하나만 잡아도 후보).

ablation에서는 '강화판 룰'(rules+struct)로 따로 집계하고 충실판(gitleaks+엔트로피) 행에는 섞지 않는다.
2026-10-25·26 실화면 dev 미탐 형식(작업기록 참고)을 2026-10-27 재구현 — 원본이 iCloud에서 오지 않아 테스트를 명세로 다시 썼다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Sequence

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
    # redis 설정·CLI 플래그 (2026-10-25 실화면 dev 미탐)
    "requirepass": "password", "masterauth": "password", "passcode": "password",
    "pat": "token",   # personal access token (`PAT: …`, v3.5) — 짧아서 정확히만 맞는다
}
KO_KEYWORDS: dict[str, str] = {
    "비밀번호": "password", "비번": "password", "암호": "password", "패스워드": "password", "비밀번": "password",   # OCR이 '호'를 빠뜨림 (v3.6)
    "토큰": "token", "인증키": "api_key", "시크릿": "api_key", "키": "api_key",
}
# 짧은 키워드(≤4자)는 정확히만. "key"를 퍼지로 풀면 "hey"·"ken"이 걸린다
_FUZZY_MIN_LEN = 5
# OCR 혼동 쌍은 편집거리 0으로 친다
_CONFUSION = str.maketrans({"0": "o", "1": "l", "|": "l", "5": "s", "8": "b", "2": "z", "6": "b", "9": "g", "$": "s"})

MIN_VALUE_LEN = 6
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9_\-]*")
_KO_WORD = re.compile(r"[가-힣]{1,8}")
_QUOTES = "\"'`“”‘’"
_VALUE = re.compile(r"[^\s\"'`“”‘’]+")  # 비밀번호에는 괄호·&·, 가 들어갈 수 있다 — 공백·따옴표에서만 끊는다
_SCHEME_WORDS = frozenset({"bearer", "basic", "token", "digest", "true", "false", "none", "null"})
# 비밀번호 자리에 오지만 값이 아닌 단어: 스키마 타입·필수 여부·불리언·가림 표시 (weak_pw 후보에서 뺀다)
_NON_VALUES = frozenset({"nil", "undefined", "required", "optional", "string", "str", "text", "number", "integer", "int",
                         "boolean", "bool", "object", "hidden", "masked", "redacted", "empty", "yes", "no", "on", "off",
                         "n/a", "unset", "changed", "invalid", "incorrect", "expired", "field", "input", "value"})
_PLACEHOLDER = re.compile(r"^(?:<[^>]*>|\{\{?[^}]*\}?\}|\$\{[^}]+\}|\$(?-i:[A-Z_][A-Z0-9_]*|[a-z_][a-z0-9_]*)(?![A-Za-z0-9])|%[A-Za-z_]+%|"
                          r"\*{3,}|x{4,}|\.{3,}|_+|-+|•+|"
                          r"your[_\-]?|example|sample|dummy|changeme|redacted|todo|insert|replace|placeholder|none|null)",
                          re.I)
_HANGUL = re.compile(r"[가-힣ㄱ-ㅎㅏ-ㅣ]")
_PARTICLE = re.compile(r"^(?:은|는|이|가|을|를|도|의|로|으로)\s*[:=]?\s*")
_FILENAME = re.compile(r"\.?[\w\-]+(?:\.[A-Za-z][A-Za-z0-9]{0,5})+|\.[A-Za-z][\w\-]*", re.A)
# '사용자 이름' 자리에 흔히 오는 계정명 (계정 맥락 없이 `admin/값`을 잡을 때만 쓴다 — 브랜치 `feature/login-v2`를 막으려고)
_USERNAMES = ("admin", "root", "user", "test", "deploy", "ops", "dev", "guest", "sa", "postgres", "mysql", "ubuntu",
              "ec2-user", "oracle", "manager", "operator", "master", "service", "svc", "backup", "readonly", "report",
              "administrator", "superuser", "jenkins", "git", "ftp", "www", "web", "app", "api", "dba", "sysadmin")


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
    return [p.lower() for p in re.split(r"[_\-\s.]+", spaced) if p]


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
        if parts[-1] == "sk":   # PAYMENT_SK·STRIPE_SK — 비밀 키 약어. 단독 'SK'는 회사명 등이라 복합어 끝일 때만 (2026-10-28)
            return "api_key"
    # 대문자 환경변수 키의 끝 조각에서 OCR이 글자를 틀렸다(`DB_PASSHoRD`, `MYSQL_R00T_PASSNORD`): camelCase로 자르면 조각이
    # 깨지므로(passho·rd) 구분자로만 나눈 끝 조각을 퍼지로 본다. 대문자 키에서만 — 소문자 식별자(`user_passed`)는 건드리지 않는다 (v3.11)
    letters = [c for c in word if c.isalpha()]
    last = re.split(r"[_\-\s.]+", word.lower())[-1].translate(_CONFUSION)
    if len(letters) >= 6 and sum(c.isupper() for c in letters) >= 0.7 * len(letters) and len(last) >= 6 and last != n:
        for k, t in KEYWORDS.items():
            if len(k) >= 6 and edit_distance(last, k.translate(_CONFUSION), 1) <= 1:
                return t
    if len(n) < _FUZZY_MIN_LEN:
        return None
    folded = n.translate(_CONFUSION)
    limit = 1 if len(n) < 8 else 2
    for k, t in KEYWORDS.items():
        if len(k) >= _FUZZY_MIN_LEN and edit_distance(folded, k.translate(_CONFUSION), limit) <= limit:
            return t
    return None


# ---- 값 모양 ----
def _classes(v: str) -> int:
    return sum(bool(re.search(p, v)) for p in (r"[a-z]", r"[A-Z]", r"[0-9]", r"[^A-Za-z0-9]"))


def _pw_shape(v: str) -> bool:
    """비밀번호처럼 생겼나: 6~64자, 공백·한글 없음, 영문자 + (숫자 또는 기호). 버전·경로·URL·이메일·날짜·포트는 제외."""
    if not 6 <= len(v) <= 64 or _HANGUL.search(v) or re.search(r"\s", v):
        return False
    if not re.search(r"[A-Za-z]", v) or not re.search(r"[^A-Za-z]", v.rstrip(".,:;)")):
        return False   # 문장 끝 마침표·쌍점만 붙은 단어(`invalid.`, `parameters:`)는 비밀번호 모양이 아니다
    if _FILENAME.fullmatch(v):   # server.key, .gitignore, id_rsa.pub, docker-compose.yml
        return False
    if re.fullmatch(r"[\w.\-]+[@a][\w.\-]+:[~/]\S*", v):   # 셸 프롬프트 `ubuntu@ip-10-0-3-17:~/api$` (v3.5)
        return False
    if re.fullmatch(r"v?\d+(?:\.\d+)+(?:[-+.][\w.]+)?", v) or "://" in v or v.count("/") >= 2 \
            or re.match(r"[/~]|\.{1,2}/|--", v) or re.fullmatch(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", v) \
            or re.fullmatch(r"\d{2,4}[-/.]\d{1,2}[-/.]\d{1,4}\S*", v) or re.fullmatch(r"[\d:.]+", v):
        return False
    return True


def _codeish(v: str) -> bool:
    """코드 식·식별자: 괄호·대괄호, self./os./process. 접두, a.b.c, snake_case·camelCase 단어 조합(숫자 없음)."""
    # 짝이 맞는 코드 모양만: `f(`, `()`, `[…]`, `{…}`, `<T>`, 끝 `;`. 괄호 하나(`Seou[869!!` — OCR이 l을 [로)는 비밀번호일 수 있다
    if re.search(r"[A-Za-z_]\w*\(|\(\)|\[[^\]\s]*\]|\{[^}\s]*\}|<\w+>|;$", v):
        return True
    if re.match(r"(?:self|this|os|process|config|settings|request|args|opts|cfg|ctx|env|req|res|app|props|params)\.", v):
        return True
    if re.fullmatch(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+", v) and not re.search(r"\d", v):
        return True
    if re.fullmatch(r"[A-Za-z_]\w+(?:\.{1,2}[A-Za-z_]\w+)+", v) and re.search(r"[a-z]{3,}\d?\.{1,2}[a-z]{3,}", v):
        return True   # `psycopg2..connect`, `os2.path` 같은 모듈·메서드 (OCR이 점을 두 번 읽기도 한다)
    if re.fullmatch(r"[A-Za-z][A-Za-z_]*\d*(?:\.[A-Za-z][A-Za-z_]*\d*)+", v):
        return True   # `TensorProto.INT32`, `km32.cluster_centers` — 각 조각이 '글자 + 끝 숫자'인 점 경로
    return bool(re.fullmatch(r"[a-z]+(?:_[a-z]+)+|[a-z]+(?:[A-Z][a-z]+)+|[A-Z][a-z]+(?:[A-Z][a-z]+)+", v))


# 호스트명 모양: 소문자·숫자·하이픈 라벨이 점으로 이어지고 글자뿐인 끝 라벨로 끝난다(`prod-db-01.internal`, `api.acme.io`).
# 숫자와 기호가 있어 "뚜렷한 비밀번호 모양"을 통과했다 — 대화 줄(`배포 대상: prod-db-01.internal`)에서 호스트명이 가려졌다.
# 룰북 5절: 혼자 있는 호스트명은 가리지 않는다 (v3.11, 잡음 벤치마크에서 24/24)
_HOSTNAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*(?:\.[a-z0-9]+(?:-[a-z0-9]+)*)*\.[a-z]{2,}")


def _strong_pw(v: str) -> bool:
    """뚜렷한 비밀번호 모양: 숫자 + (기호 또는 대소문자 혼합), 코드 식별자 아님. 키워드가 같은 블록에 없을 때 쓰는 엄격한 조건."""
    if not _pw_shape(v) or _codeish(v) or v[-1] in ".,:" or re.fullmatch(r"[0-9a-fA-F]+(?:-[0-9a-fA-F]+)*-?", v) \
            or _HOSTNAME.fullmatch(v.lstrip(":=")):   # OCR이 라벨 뒤 공백을 지우면 `대상:prod-db-01.internal`
        return False   # `psycopg2.`, 커밋·UUID 조각 `1f5e6684-1` (실화면 dev 오탐)
    has_d = any(c.isdigit() for c in v)
    has_s = bool(re.search(r"[^A-Za-z0-9]", v))
    mixed = any(c.islower() for c in v) and any(c.isupper() for c in v)
    return has_d and (has_s or mixed) and sum(c.isalpha() for c in v) >= 2


def _camel_words(v: str) -> bool:
    """사람이 지은 이름처럼 단어로 나뉘나: GitHubActions, JSONParser, iPhone, grafana."""
    return bool(re.fullmatch(r"(?:[A-Z]{2,}(?=[A-Z][a-z]|$)|[A-Z]?[a-z]{2,}|[a-z])+", v))


def _random_alpha(v: str) -> bool:
    """숫자·기호 없이 대소문자만 무작위로 섞인 생성 비밀번호(`VfNEGNpxRUF`, `ugIBUZLqqapzGdW`). 단어 조합(camelCase)은 제외.
    키워드 라벨이 옆·위에 있는 칸에서만 쓴다 — 라벨 없이 쓰면 식별자·약어를 잡는다 (v2 관리자 화면 미탐, 2026-10-28)."""
    if not 8 <= len(v) <= 40 or not re.fullmatch(r"[A-Za-z0-9]+", v) or _camel_words(v):
        return False
    return any(c.islower() for c in v) and sum(c.isupper() for c in v[1:]) >= 2


def _symbolic_pw(v: str) -> bool:
    """숫자 없이 기호와 대소문자로 된 생성 비밀번호(`KqQ$jg!Y%%^o`): 8자 이상, 비밀번호 기호 2개 이상, 대소문자 섞임 (v3.6)."""
    return (8 <= len(v) <= 64 and len(re.findall(r"[!@#$%^&*]", v)) >= 2 and bool(re.search(r"[a-z]", v))
            and bool(re.search(r"[A-Z]", v)) and not _codeish(v) and not re.search(r"\s|[가-힣]", v))


def _secretish(v: str) -> bool:
    """라벨 아래·옆 칸의 값으로 받아 줄 만한가: 비밀번호 모양이거나, 길고(≥12) 문자 종류 2개 이상인 키·토큰 모양.
    경로·URL·파일 이름·디스크 사용량(`21%`) 같은 화면 잡동사니는 제외."""
    if _codeish(v) or _PLACEHOLDER.match(v) or _HANGUL.search(v) or _FILENAME.fullmatch(v):
        return False
    if re.match(r"[~/#]|\.{1,2}/", v) or "://" in v or re.search(r"\d%", v) or re.fullmatch(r"[a-z]+(?:[./_-][a-z]+)+", v):
        return False
    return _pw_shape(v) or (len(v) >= 12 and _classes(v) >= 2 and not re.fullmatch(r"[A-Za-z]+(?:[ _-][A-Za-z]+)*", v))


_PW_KEYWORDS = frozenset(k for k, t in KEYWORDS.items() if t == "password")
# 값이 해시처럼 생겨도 가릴 만큼 분명한 시크릿 키 이름(룰북 v3.8.1 2절 단서 `client_secret = 9f8e…`). 흔한 `key`(`cache_key`,
# `primary_key`)·서명·CSRF·헤더 이름은 뺀다 — 그 뒤의 hex·base64는 대개 해시·식별자다
_SECRET_KEY_NAMES = frozenset(k for k, t in KEYWORDS.items() if t in ("api_key", "token")) - {
    "key", "auth", "authorization", "bearer", "jwt", "sig", "signature", "csrf", "csrftoken", "csrfmiddlewaretoken", "pat",
    "dockerconfigjson", "idtoken"}
_NOT_SECRET_NAME = re.compile(r"(?i)page|next|cursor|continu|sync|csrf|xsrf|state|nonce|hash|digest|checksum|public")


def secret_key_name(word: str) -> bool:
    """`client_secret`, `X-Api-Key`, `JWT_SECRET`, `accessToken` — 끝 조각(또는 끝 두 조각)이 시크릿 이름이다. OCR 혼동 문자는 접어서 본다.
    `cache_key`, `next_page_token`, `api_key_hash`는 아니다."""
    if _NOT_SECRET_NAME.search(word):
        return False
    forms = {_norm(word).translate(_CONFUSION)}
    for parts in (_parts(word), [p for p in re.split(r"[_\-\s.]+", word.lower()) if p]):
        parts = [p.translate(_CONFUSION) for p in parts]
        forms |= {parts[-1], "".join(parts[-2:])} if parts else set()
    return bool(forms & _SECRET_KEY_NAMES)


def _weak_pw_key(word: str) -> bool:
    """약한 값(D2)을 받을 만큼 분명한 비밀번호 키: 정확히 일치하는 키워드거나 복합어의 한 조각(`DB_PASS`, `adminPassword`).
    퍼지 일치(`passed` → passwd)와 단독 `pass`·`pw`(주석 `# 1st pass: check …`)는 아니다.
    OCR이 틀린 키는 혼동 문자 접기(`PASSW0RD`)와 구분자로만 나누기(`DB_PASSwORD` — camelCase로 자르면 passw·ord)까지만 본다
    (실화면 렌더 D2 확인에서 `MYSQL_ROOT_PASSWORD=changeme`가 글꼴 4종 모두 미탐, 2026-11-06)."""
    n = _norm(word).translate(_CONFUSION)
    if n in _PW_KEYWORDS and n not in ("pass", "pw"):
        return True
    plain = [p for p in re.split(r"[_\-\s.]+", word.lower()) if p]
    return any(len(parts) >= 2 and any(p.translate(_CONFUSION) in _PW_KEYWORDS for p in parts)
               for parts in (_parts(word), plain))


# 파일 경로 모양: `/a/b`, `~/a`, `./a`, `C:\a\b` — 구분자로 나뉜 이름들뿐이고 비밀번호 기호(! @ # $ …)가 없다.
# 이름마다 구분자로 끝나게 쓴다(`(?:이름+구분자)*이름*`): 구분자를 선택으로 둔 `(?:이름+구분자?)*`는 받는 글자는 같지만
# 나누는 방법이 지수로 늘어 `/`로 시작하는 긴 base64 값(`DB_PASSWORD=/AbC…+x`)에서 끝나지 않았다 — v3.8.2의 탐지가 멈추던 버그
_PATH_VALUE = re.compile(r"(?:[A-Za-z]:[\\/]|~?/|\.{1,2}[\\/])(?:[\w.\-~]+[\\/])*[\w.\-~]*")

# 사전 단어뿐인 비밀번호 — 숫자·기호가 없어도 비밀번호 전용 자리에서는 값으로 본다 (룰북 D2의 약한 단어 + 흔한 기본값)
_COMMON_WEAK = frozenset({"admin", "root", "letmein", "changeit", "changeme", "welcome", "qwerty", "master", "guest", "toor",
                          "administrator", "passw0rd", "iloveyou", "monkey", "dragon", "sunshine", "superman", "abc123"})
_WEAK_NON = frozenset({"null", "none", "true", "false", "unknown", "default", "encrypted", "hashed", "disabled", "enabled",
                       "password", "passwd", "secret", "token", "user", "username", "prompt", "stdin", "file", "auto"})


def _weak_slot_value(v: str) -> bool:
    """비밀번호 전용 자리(표의 비밀번호 열, 라벨 옆 칸, 로그인 명령의 -p, `계정 / 값`, 질문에 대한 답)에 온 값으로 받을 만한가.
    숫자뿐(`3817`)·사전 단어(`letmein`)·짧은 값도 받는다 — 값 모양이 아니라 자리가 증거다(룰북 D2의 연장, v3.9).
    값이 아닌 표시(null·hidden·${VAR}), 날짜·시각·버전·연도, 파일 이름·경로·코드 식은 뺀다."""
    if not 4 <= len(v) <= 64 or re.search(r"\s", v) or _HANGUL.search(v):
        return False
    if (_PLACEHOLDER.match(v) and v.lower() != "changeme") or v.lower().strip("()[]<>") in _SCHEME_WORDS | _NON_VALUES | _WEAK_NON:
        return False
    if _FILENAME.fullmatch(v) or _PATH_VALUE.fullmatch(v) or "://" in v or v.startswith("--") or _codeish(v):
        return False
    if re.fullmatch(r"\d{1,4}([-/.:])\d{1,2}(?:\1\d{1,4})*\.?|\d+(?:\.\d+)+|(?:19|20)\d{2}|\d+(?:px|ms|mb|gb|kb|%)?", v, re.I) \
            and not re.fullmatch(r"\d{4,}", v):
        return False   # 날짜·시각·버전·IP·단위 붙은 수
    return not re.fullmatch(r"(?:19|20)\d{2}", v)   # 연도


def literal_password_slot(text: str, s: int, e: int) -> bool:
    """비밀번호 자리 값이 코드의 변수·식이 아니라 적어 둔 값(리터럴)인가 — 룰북 D2(약한 값 후보)·D3(판별기 구제)의 조건.
    따옴표 값, URL 파라미터, 대문자 환경변수 키(`DB_PASSWORD=admin`), YAML·라벨의 쌍점(`password: admin`), 줄 맨 앞·`;` 뒤의
    붙여 쓴 `=`(.env·ini·ADO.NET)만. 코드의 `password = username`, `f(password=passwd)`, `kwargs[`는 아니다
    (시크릿 없는 코드 3,000파일에서 이 조건 없이 약한 값·D3를 켜면 마스킹 스팬 +113, 2026-11-06)."""
    v = text[s:e]
    if re.search(r"[\[\](){},\s]", v) or _codeish(v.strip("\"'`")) or _norm(v) in _PW_KEYWORDS:
        return False   # 식·식별자, 그리고 `password=password`(변수 전달)·`password: password`(문서 예시)
    if _PATH_VALUE.fullmatch(v.strip("\"'`")):
        return False   # 셸의 작업 폴더 `PWD=/home/ubuntu/app`, CI 로그 `pwd: /srv/app` — 키워드 `pwd`와 이름이 같을 뿐이다 (v3.8.2)
    after = text[e:e + 3]
    prefix = text[text.rfind("\n", 0, s) + 1:s]
    if re.search(r"[?&][\w\-]+=$", prefix):
        return True
    m = re.search(r"([A-Za-z_][\w.\-]*)([\"']?)(\s*)([:=])(\s*)([\"']?)$", prefix)
    if not m:
        return False
    key, before = m.group(1), prefix[:m.start(1)]
    letters = [c for c in key if c.isalpha()]
    lower = sum(c.islower() for c in letters)
    # OCR이 대문자 키에 소문자를 섞는다(`PASSwoRD`) — 소문자 2개·25%까지는 대문자 키로 본다(`Password`·`DBPass`는 아니다)
    if letters and letters[0].isupper() and lower <= 2 and lower * 4 <= len(letters) \
            and not before.rstrip().endswith(("(", ",")):
        return True   # 환경변수 `DB_PASSWORD=admin`, `PGPASSWORD=postgres psql …`
    if re.match(r"\s*[|=,)]| [a-z]", after):
        return False   # 타입 주석·기본값·인자(`password: bytes | str`, `password: str = None`, `password: bytes,`), 문장(`password: Available when …`)
    if before[-1:] and before[-1] in _QUOTES and not m.group(2) and after[:1] and after[0] in _QUOTES:
        return False   # 문자열 하나 `"passwd:gecos"` — 키:값이 아니라 이름이다
    if m.group(6) or m.group(4) == ":":
        return True
    return not m.group(3) and not m.group(5) and re.fullmatch(r"(?:.*;)?\s*(?:export\s+)?", before) is not None


_ENV_KEY_LINE = re.compile(r"[ \t]*(?:\d{1,4}[ \t]+)?(?:export[ \t]+)?[A-Z][A-Z0-9_]*=")


def _value_piece(p: str) -> bool:
    """OCR 공백으로 갈린 값의 조각처럼 생겼나: 값에 쓰는 글자뿐이고 숫자가 있거나 대소문자가 섞였다. 다른 할당(`PORT=8080`)은 아니다."""
    return (re.fullmatch(r"[A-Za-z0-9_\-+/=.!@#$%^&*]{2,24}", p) is not None and "=" not in p.rstrip("=")
            and (any(c.isdigit() for c in p) or (any(c.islower() for c in p) and any(c.isupper() for c in p))))


def _placeholder_value(v: str) -> bool:
    """값 자리의 자리 표시(`<…>`, `${…}`, `***`, `----`, `_name`, `--option`)인가. 대시·밑줄 하나로 시작하는 무작위 값
    (`-kTqW7NLpXbRc…` — base64url 비밀번호)은 자리 표시가 아니다: 숫자와 대소문자가 다 있고 8자 넘게 이어질 때만 (v3.10)."""
    m = _PLACEHOLDER.match(v)
    if m and m.group() in ("-", "_") and re.fullmatch(r"[-_][A-Za-z0-9+/=_\-]{8,}", v.replace(" ", "")) \
            and re.search(r"\d", v) and re.search(r"[a-z]", v) and re.search(r"[A-Z]", v):
        return False
    return m is not None


def _value_at(text: str, pos: int, url_context: bool = False, allow_space: bool = False,
              weak_pw: bool = False, url_hash: bool = True) -> tuple[int, int] | None:
    if pos < len(text) and text[pos] in _QUOTES:     # -p'값', password '값'
        pos += 1
    m = _VALUE.match(text, pos)
    if not m:
        return None
    s, e = m.start(), m.end()
    if url_context:  # ?token=X&state=y → & 와 # 에서 끊는다
        # url_hash=False: 비밀번호 파라미터는 `#`에서 끊지 않는다 — 사람이 적은 `?password=Maple#2997*`의 `#`는 값의 글자다 (v3.11)
        cut = re.compile(r"[&#]" if url_hash else "&").search(text, s, e)
        if cut:
            e = cut.start()
    nk = re.compile(r";(?=\s?[A-Za-z][A-Za-z ]{1,24}=)").search(text, s, e)   # ADO.NET `Password=값;Encrypt=True`
    if nk:
        e = nk.start()
    cut = text.find("</", s, e)          # <DB_PASSWORD>값</DB_PASSWORD>
    if cut != -1:
        e = cut
    h = _HANGUL.search(text, s, e)       # 값에 붙은 조사: Dragon1341!이야 → Dragon1341!
    if h:
        e = h.start()
    while e > s and text[e - 1] in ",;":   # 문장·목록 구분자만 뗀다. '!', ')' 는 비밀번호의 일부일 수 있다
        e -= 1
    if h and e > s and text[e - 1] in "([{":   # 값 뒤 괄호 속 한글 메모 `5eoul672*(다음주에 바꿀 예정)` (v1 test terminal_013)
        e -= 1
    # 짝 없는 닫는 괄호·쌍점은 코드 문법이다: 타입 주석 `token: Token):`, `<value>.` (v3.2, 시크릿 없는 코드 오탐)
    while e > s and (text[e - 1] in ":." and text[e - 2:e - 1] in ")]}>" or
                     text[e - 1] in ")]}>" and text.count("([{<"[")]}>".index(text[e - 1])], s, e) == 0):
        e -= 1
    v = text[s:e]
    if v[:1] in "{([<" and not re.search(r"[)\]}>]", v):
        return None   # 여는 괄호로 시작해 닫히지 않는 값(`{name:`)
    if re.fullmatch(r"\d{1,4}([-/.])\d{1,2}\1\d{1,4}\.?", v):
        return None   # 날짜 `06.01.2023.`
    if allow_space and (len(v) < MIN_VALUE_LEN or not _pw_shape(v)) and text[e:e + 1] == " ":
        # OCR이 값 중간에 공백을 넣었다: "password: Gks rmf1333!!" — 같은 줄, 뒤 조각이 짧고 그 뒤가 줄 끝·넓은 칸·한글일 때만
        m2 = _VALUE.match(text, e + 1)
        if m2 and len(m2.group()) <= 14:
            after = text[m2.end():m2.end() + 2]
            joined = v + m2.group()
            if (after == "" or after[0] == "\n" or after == "  " or _HANGUL.match(after) or m2.group()[0] in "_!@#$%^&*+=~") \
                    and _pw_shape(joined) and re.search(r"\d", joined) and len(v) >= 2:
                e = m2.end()
                v = text[s:e]
    if allow_space and text[e:e + 1] == " " and _ENV_KEY_LINE.fullmatch(text[text.rfind("\n", 0, s) + 1:s]):
        # v3.10: 대문자 환경변수 줄 `DB_PASSWORD=-kTqW7NLp XbRc mh42vzsdfYe` — OCR이 값 안에 공백을 둘 넣어 세 조각이 됐다(큰 글씨
        # 터미널). 위 조건은 앞 조각이 비밀번호 모양이 아닐 때 조각 하나만 잇는다. 줄 끝까지 값 조각(숫자가 있거나 대소문자가 섞임)
        # 뿐일 때만 줄 끝까지 — 뒤가 명령(`PGPASSWORD=값 psql -h …`)·다른 할당(`DB_PORT=5432`)이면 잇지 않는다
        line_end = text.find("\n", e)
        rest = text[e + 1:len(text) if line_end == -1 else line_end].rstrip()
        parts = rest.split(" ")
        if 1 <= len(parts) <= 3 and all(_value_piece(p) for p in parts) and _pw_shape((v + rest).replace(" ", "")):
            e = e + 1 + len(rest)
            v = text[s:e]
    if weak_pw:
        # 룰북 v3.8.1 D2: 호스트가 없는 비밀번호 할당(`DB_PASSWORD=admin`, `password=1234`)은 약한 값도 가린다 — 길이 4부터,
        # 사전 단어·한 종류 문자도 후보. 값이 아닌 자리 표시(`password: true`, `password: string`)만 뺀다
        # `changeme`는 룰북 D2가 직접 든 약한 단어 — 템플릿 표시 목록(_PLACEHOLDER)에 있어도 호스트가 없으면 가린다
        if len(v) < 4 or _HANGUL.search(v) or (_placeholder_value(v) and v.lower() != "changeme") \
                or v.lower() in _SCHEME_WORDS | _NON_VALUES:
            return None
        if literal_password_slot(text, s, e):
            return s, e
        # 코드의 변수·식이면 아래 기존 문턱으로 본다
    if len(v) < MIN_VALUE_LEN or _HANGUL.search(v) or _placeholder_value(v) or v.lower() in _SCHEME_WORDS:
        return None
    if " " not in v:
        if _classes(v) < 2 and len(v) < 16:
            return None  # "administrator" 같은 사전 단어
        if re.fullmatch(r"[A-Za-z]+", v) and len(v) < 20:
            return None
    return s, e


# 둘째 꼴: OCR이 `=`를 빠뜨렸다(`mailer password: str "값"`) — 문자열 타입 이름 바로 뒤가 따옴표일 때만 (v3.11)
_TYPED_ASSIGN = re.compile(r"[ \t]*:[ \t]*[A-Za-z_][\w.]*(?:\[[\w.\[\], |]{0,24}\])?(?:[ \t]*\|[ \t]*None)?[ \t]*=[ \t]*(?=[\"'])"
                           r"|[ \t]*:[ \t]*(?:str|string|String|bytes|SecretStr)[ \t]+(?=[\"'])")
_PREFIXED_QUOTE = re.compile(r"\\?[\"'`”’]?[ \t]*(?::=|=>|[:=])[ \t]*[A-Za-z]{1,2}(?=([\"'])[^\s\"']{6,}\1)")


def _after_keyword(text: str, kw_start: int, kw_end: int, strong_kw: bool) -> list[tuple[int, str]]:
    """키워드 바로 뒤에 올 수 있는 자리들: (값 시작 위치, slot)."""
    out = []
    rest = text[kw_end:kw_end + 24]
    m = re.match(r"\s*:?\s*(?:bearer|basic|token|digest)\s+", rest, re.I)   # Authorization: Bearer X — 할당보다 먼저
    if m:
        out.append((kw_end + m.end(), "header"))
    # v3.10: 타입 주석이 붙은 할당 `mailer_password: str = "값"`(dataclass·pydantic 필드, TS `password: string = "값"`). 아래 할당
    # 자리는 첫 쌍점 바로 뒤의 `str`을 값으로 보고 버렸다(레드팀 실사용 6건, 구조 후보 0). `=` 뒤가 따옴표 값일 때만 —
    # `= None`·`= Field(...)`·`= os.environ[...]`은 값이 아니다. 타입 이름이 후보가 되지 않게 할당 자리보다 먼저 본다
    m = _TYPED_ASSIGN.match(text, kw_end)
    if m:
        out.append((m.end(), "assign"))
    m = re.match(r"\\?[\"'`”’]?\s*(?::=|=>|->|[:=])\s*(?:\\(?=[\"']))?(?:[•·](?=\s))?\s*", rest)   # 할당·헤더 ("apiKey": "값", 이스케이프 JSON \"password\": \"값\")
    if m and m.end() > 0 and re.search(r"[:=>]", m.group()):
        out.append((kw_end + m.end(), "assign"))
    # v3.10: 할당 구분자와 여는 따옴표 사이의 한두 글자 — OCR이 끼워 읽은 잡글자(`"X-Api-Key":R"…"`)이거나 파이썬 문자열
    # 접두어(`b"…"`, `rb'…'`). 위 할당 자리는 그 한두 글자를 값으로 보고 버린다. 같은 줄에서 닫히는 공백 없는 따옴표 값일 때만
    m = _PREFIXED_QUOTE.match(text, kw_end)
    if m:
        out.append((m.end(), "assign"))
    if rest.startswith(">") and re.search(r"<[\w .\-]{0,30}$", text[max(0, kw_start - 31):kw_start]) and \
            (kw_start > 0 and text[kw_start - 1] == "<" or re.search(r"<[\w .\-]*[ _]$", text[max(0, kw_start - 31):kw_start])):
        out.append((kw_end + 1, "assign"))   # <DB_PASSWORD>값</DB_PASSWORD>, OCR이 태그 이름을 띄운 `<MASTER_ PASSwoRD>값`
    m = re.match(r"\s*[\"']\s+[\"'](?=\S)", rest)   # OCR이 '='를 따옴표로 읽었다: db_password “ ‘값” (실화면 dev terminal_015)
    if m and strong_kw:
        out.append((kw_end + m.end(), "assign"))
    m = re.match(r"(?:[ \t]{2,}|\t)\s*", rest)                  # UI 라벨: 공백 2개 이상
    if m:
        out.append((kw_end + m.end(), "label"))
    m = re.match(r"\s+(?:is|was|will be|should be)\s+(?:now\s+)?", rest, re.I)   # the staging password is X
    if m:
        out.append((kw_end + m.end(), "space"))
    elif strong_kw and re.match(r" (?=\S)", rest):               # REGISTRY_PASSWORD 값 (OCR이 칸 사이를 공백 하나로)
        out.append((kw_end + 1, "space"))
    elif strong_kw and re.match(r"[\"'`]\s?['\"]? (?=\S)|[\"'`] (?=\S)", rest) and re.search(r"[\"'`]$", text[:kw_start]):
        out.append((kw_end + len(re.match(r"[\"'`]\s?['\"]? ", rest).group()), "space"))   # `"PASSWORD' 값"` (OCR이 `": "`를)
    return out


def _is_strong_kw(word: str) -> bool:
    """공백 하나 뒤 값을 받아도 될 만큼 분명한 키워드: 복합어(DB_PASSWORD, adminPassword)거나 6자 이상 키워드 그 자체,
    또는 비밀번호 약어(pw·pwd·pass — 값은 숫자 포함 비밀번호 모양이어야 한다, 아래 space 조건)."""
    n = _norm(word)
    return len(_parts(word)) >= 2 or (len(n) >= 6 and n in KEYWORDS) or n in ("pw", "pwd", "pass", "passwd")


_LOGIN_CMD = re.compile(r"\b(?:login|mysql|mysqldump|mariadb|psql|mongo(?:sh)?|sshpass|ftp|lftp|smbclient|"
                        r"htpasswd|ldapsearch|sqlcmd|influx|clickhouse-client)\b", re.I)


def _weak_token(text: str, pos: int, need_mark: bool) -> tuple[int, int] | None:
    """pos에서 시작하는 토큰(따옴표는 벗긴다)이 약한 비밀번호 값이면 그 구간. need_mark: 자리가 덜 분명할 때 —
    숫자·기호가 있거나 흔한 약한 단어여야 한다(`-p mydb`, `--password prompt`는 아니다)."""
    m = re.match(r"([\"'`]?)([^\s\"'`]+)", text[pos:])
    if not m:
        return None
    val = m.group(2).rstrip(",;")
    if not _weak_slot_value(val) or (need_mark and not (re.search(r"\d|[!@#$%^&*]", val) or val.lower() in _COMMON_WEAK)):
        return None
    a = pos + m.start(2)
    return a, a + len(val)


_GLUED_KEY = re.compile(r"(?m)^[ \t]*[a-z][a-z0-9]*(?:_[a-z0-9]+)*_(password|passwd|secret|token)([A-Z0-9][^\s\"'`]{7,63})[ \t]*$")
_DASH_ASSIGN = re.compile(r"(?m)^[ \t]*(?:\d{1,4}[ \t]+)?([A-Z][A-Z0-9]*(?:[_ ][A-Z0-9]+)*)-([A-Za-z0-9+/=]{16}[^\s\"'`]{0,112})[ \t]*$")


def find_structural_candidates(text: str, block: int = 0) -> list[Span]:
    hits: list[Hit] = []

    # 1) 영문 키워드 자리 (assign / label / header / space)
    for m in _WORD.finditer(text):
        typ = match_keyword(m.group())
        if not typ:
            continue
        if re.search(r"arn:aws[\w-]*:[\w-]*:[\w-]*:\d*:?$", text[max(0, m.start() - 80):m.start()]):
            continue   # AWS ARN의 리소스 종류 `arn:aws:secretsmanager:…:secret:이름` — 이름은 시크릿 값이 아니다 (v3.5)
        in_url = m.start() > 0 and text[m.start() - 1] in "?&"   # ?token=X&y → 값은 & 앞까지
        strong = _is_strong_kw(m.group())
        for pos, slot in _after_keyword(text, m.start(), m.end(), strong):
            v = _value_at(text, pos, url_context=in_url, allow_space=typ == "password", url_hash=typ != "password",
                          weak_pw=typ == "password" and (slot == "assign" or in_url) and _weak_pw_key(m.group()))
            if not v:
                continue
            val = text[v[0]:v[1]]
            if slot == "space" and (_codeish(val) or val[-1] in ":." or
                                    not (_pw_shape(val.replace(" ", "")) or (len(val) >= 16 and _classes(val) >= 2))):
                continue
            if slot == "space" and _norm(m.group()) in ("pw", "pwd", "pass", "passwd") and not re.search(r"\d", val):
                continue   # `pass the test` 같은 문장 — 약어 키워드 뒤 값은 숫자가 있어야 한다
            if slot == "space" and re.match(r"[A-Za-z_][\w.\-]*=", val):
                continue   # `STRIPE SECRET KEY=값` — 'SECRET' 뒤 공백 값이 아니라 다음 키워드의 할당이다 (v3.4)
            if val[0] in ":" or (slot == "assign" and re.fullmatch(r":[\w-]+", val)):
                continue   # Lisp 키워드·심볼 `:print-x`
            hits.append(Hit(v[0], v[1], typ, "url" if in_url else slot))
            break

    # 1-b) v3.10: OCR이 키와 값 사이 구분자를 잃은 줄 — 위 1)은 키+값을 한 단어로 읽어 키워드를 못 찾고, 엔트로피가 낸 `키+값`
    # 덩어리는 판별기가 해시로 내린다(레드팀 실사용 4건)
    for m in _GLUED_KEY.finditer(text):
        # 키-값 표의 키 칸과 값 칸이 붙어 읽힘: `mailer_passwordPineDusk672_`. 줄 전체가 `소문자 snake_case 키(키워드로 끝남)` +
        # `대문자·숫자로 시작하는 뚜렷한 비밀번호 모양`일 때만 — camelCase 식별자(`reset_passwordV2Handler`)는 숫자 둘 이상 조건에서 빠진다
        val = m.group(2).rstrip(",;")
        if len(val) >= 8 and _strong_pw(val) and sum(c.isdigit() for c in val) >= 2:
            hits.append(Hit(m.start(2), m.start(2) + len(val), KEYWORDS[m.group(1)], "glued"))
    for m in _DASH_ASSIGN.finditer(text):
        # 할당의 `=`를 `-`로 읽음: `CLIENT SECRET-9b04e7…`, `DB_PASSWORD-YfwzyzMT…`. 줄 맨 앞의 대문자 환경변수 꼴 키(분명한
        # 키워드로 끝남, `_`가 공백으로 읽힌 것도) + `-` + 줄 끝까지 이어지는 16자 이상 값(문자 종류 둘 이상, 단어 조합 아님).
        # 대문자 제목(`SECRET-MANAGEMENTOVERVIEW2024`)처럼 한 가지 대소문자 단어에 숫자만 붙은 것은 아니다
        key, val = m.group(1).replace(" ", "_"), m.group(2)
        typ = match_keyword(key)
        if typ and _is_strong_kw(key) and _classes(val) >= 2 and not _codeish(val) and not _camel_words(val) \
                and not _PLACEHOLDER.match(val) and not re.fullmatch(r"(?:[A-Z]+|[a-z]+|[A-Z][a-z]+)\d{0,4}", val):
            hits.append(Hit(m.start(2), m.end(2), typ, "assign"))

    # 2) 한국어 키워드: "비번 X", "비밀번호는 X", "임시 비밀번호: X", "비 밀 번 호:X", "비번도 바뀌었나요? 예전 거 X"
    ko_text, back = _squeeze_spaced_keyword(text)
    for m in _KO_WORD.finditer(ko_text):
        word = m.group()
        for k, typ in KO_KEYWORDS.items():
            i = word.find(k)
            # 앞에 붙는 수식은 3자까지(임시비밀번호, 서버비번, 관리자비밀번호). 비밀번호·비번·패스워드는 뚜렷해서 6자까지
            # (`스테이징비번`, `데이터베이스비밀번호` — v1 test terminal_013, 2026-10-28)
            if i == -1 or i > (6 if k in ("비밀번호", "비번", "패스워드") else 3):
                continue
            if k == "키" and not (i > 0 and word[i - 1] in "증크스"):   # '키' 단독은 너무 흔하다 (인증키·시크릿키·액세스키만)
                continue
            tail = word[i + len(k):]      # 붙어 있는 조사: 비밀번호는, 비번이
            if tail and not _PARTICLE.match(tail):
                continue
            pos = m.start() + i + len(k) + len(tail)
            pm = _PARTICLE.match(ko_text[pos:pos + 6])
            pos += pm.end() if pm else 0
            pos += len(ko_text[pos:]) - len(ko_text[pos:].lstrip(" \t:="))
            v = _value_at(ko_text, pos, allow_space=typ == "password")
            wm = re.match(r"[^\s\"'`“”‘’가-힣ㄱ-ㅎㅏ-ㅣ]{4,64}", ko_text[pos:]) if not v and typ == "password" and k != "암호" else None
            wv = wm.group().rstrip(".,;") if wm else ""
            if wv and wv[-1] in ")]}" and wv.count("([{"[")]}".index(wv[-1])]) == 0:
                wv = wv[:-1]   # `(비번 3118)` — 짝 없는 닫는 괄호
            if v:
                hits.append(Hit(back(v[0]), back(v[1]), typ, "korean"))
            elif wv and _weak_slot_value(wv) and (re.search(r"\d|[!@#$%^&*]", wv) or wv.lower() in _COMMON_WEAK) \
                    and not _KO_UNIT.match(ko_text[pos + len(wv):pos + len(wv) + 5]):
                # v3.9: `비번 1234`, `비밀번호는 089613 입니다`, `PW 대신 비번 changeit` — 숫자뿐·사전 단어도 키워드 바로 뒤면 값이다.
                # 단위가 붙은 수(`비밀번호 2024년`, `비밀번호 90일`)와 숫자·기호 없는 영어 단어(`비밀번호 reset 방법`)는 아니다
                hits.append(Hit(back(pos), back(pos + len(wv)), typ, "korean"))
            elif typ == "password":
                # 문장 안 키워드: 뒤 40자(줄 넘김 포함) 안의 뚜렷한 비밀번호 모양 토큰
                window_end = min(len(ko_text), pos + 40)
                for t in re.finditer(r"[^\s\"'`]+", ko_text[pos:window_end]):
                    v2 = _value_at(ko_text, pos + t.start())
                    rv = re.match(r"[A-Za-z0-9]+(?=\s|$|[가-힣])", ko_text[pos + t.start():])
                    if not v2 and rv and _random_alpha(rv.group()):   # `예전 거 XewvubeeGVzfhqF 로는` (v3.5)
                        v2 = (pos + t.start(), pos + t.start() + rv.end())
                    if v2 and (_strong_pw(ko_text[v2[0]:v2[1]]) or _random_alpha(ko_text[v2[0]:v2[1]])
                               or _symbolic_pw(ko_text[v2[0]:v2[1]])):
                        hits.append(Hit(back(v2[0]), back(v2[1]), typ, "korean"))
                        break
                else:
                    g = next((g for g in _HANGUL_GLUED.finditer(ko_text, pos, window_end) if _hangul_glued_pw(g.group())), None)
                    if g:
                        hits.append(Hit(back(g.start()), back(g.end()), typ, "korean"))
            break

    # 3) 플래그: -pX, -p'X', --password X, --token=X, --requirepass X
    for m in re.finditer(r"(?<!\S)(-[pP](?=\S)|--?(?:pass(?:word)?|pwd|requirepass|masterauth|token|secret|api[-_]?key|key|auth)"
                         r"(?:[= ]|$))", text):
        g = m.group().lower()
        typ = "password" if re.match(r"-p$|--?(?:pass|pwd|requirepass|masterauth)", g) else \
            ("token" if "token" in g or "auth" in g else "api_key")
        v = _value_at(text, m.end())
        if v and not _codeish(text[v[0]:v[1]]) and not (len(g) == 2 and (
                re.search(r"[\[(]", text[v[0]:v[1]]) or re.fullmatch(r"[a-z]+(?:-[a-z]+)*", text[v[0]:v[1]]))):
            hits.append(Hit(v[0], v[1], typ, "flag"))   # 붙은 `-p`는 수식(`-proba[:`)일 수 있다
    for m in re.finditer(r"(?<=\S)-p(?=['\"])", text):   # OCR이 `-p` 앞 공백을 지웠다: root-p'Dragon_1977$'
        v = _value_at(text, m.end())
        if v and _pw_shape(text[v[0]:v[1]]):
            hits.append(Hit(v[0], v[1], "password", "flag"))
    # 로그인 명령의 `-p 값`(공백), redis-cli -a 값, curl -u user:값
    for line_m in re.finditer(r"[^\n]+", text):
        line, off = line_m.group(), line_m.start()
        if _LOGIN_CMD.search(line):
            for m in re.finditer(r"(?<!\S)(?:-p|--password)\s+(?=\S)", line):
                v = _value_at(text, off + m.end(), allow_space=True)
                if v and _pw_shape(text[v[0]:v[1]].replace(" ", "")):   # OCR 공백 `-p Dragon _657!!`
                    hits.append(Hit(v[0], v[1], "password", "flag"))
        if re.search(r"\bredis-cli\b", line):
            for m in re.finditer(r"(?<!\S)(?:-a|--pass)\s+(?=\S)", line):
                v = _value_at(text, off + m.end()) or _weak_token(text, off + m.end(), need_mark=False)
                if v:
                    hits.append(Hit(v[0], v[1], "password", "flag"))
        # v3.9: 약한 값(`-padmin`, `-p 1234`, `--password=letmein`) — 값 모양 문턱(6자·두 종류 문자)에 걸려 빠지던 것.
        # mysql 계열은 -p가 비밀번호(-P가 포트), sshpass -p는 항상 비밀번호. psql·ssh의 -p는 포트라 건드리지 않는다
        if re.search(r"\b(?:mysql|mysqldump|mysqladmin|mariadb|sshpass)\b", line):
            for m in re.finditer(r"(?<!\S)-p( ?)(?=[^\s\-])", line):
                sshpass = bool(re.search(r"\bsshpass\b", line[:m.start()]))
                v = _weak_token(text, off + m.end(), need_mark=bool(m.group(1)) and not sshpass)   # `-p mydb`는 DB 이름일 수 있다
                if v:
                    hits.append(Hit(v[0], v[1], "password", "flag"))
        for m in re.finditer(r"(?<!\S)--(?:password|passwd|requirepass|masterauth)(=| +)(?=[^\s\-])", line):
            v = _weak_token(text, off + m.end(), need_mark=m.group(1) != "=")
            if v:
                hits.append(Hit(v[0], v[1], "password", "flag"))
        for m in re.finditer(r"(?<!\S)(?:-[a-zA-Z]*u|--user)\s+[\w.\-@]{1,40}:(?=\S)", line):
            v = _value_at(text, off + m.end())
            if v and _pw_shape(text[v[0]:v[1]]):
                hits.append(Hit(v[0], v[1], "password", "flag"))
        if re.search(r"\b(?:curl|wget|http|httpie)\b", line):
            # curl -u "admin:pw" — 따옴표로 감싼 user:pass (OCR이 `-u`를 `−ü`·`u`로 읽어도), v2 dev ide_022·064
            for m in re.finditer(r"[\"'][\w.\-@]{1,40}:(?=[^\s\"'/])", line):
                v = _value_at(text, off + m.end())
                if v and _pw_shape(text[v[0]:v[1]]) and not re.match(r"//|\d+(?:/|$)", text[v[0]:v[1]]):
                    hits.append(Hit(v[0], v[1], "password", "flag"))

    # 4) URL 자리: ?token=X, &api_key=X, https://X@host, https://user:비밀번호@host
    for m in re.finditer(r"[?&](?:access_?token|token|api_?key|key|secret|auth|sig(?:nature)?|password)=", text, re.I):
        v = _value_at(text, m.end(), url_context=True, url_hash=not m.group().lower().endswith("password="))
        if v:
            hits.append(Hit(v[0], v[1], "token", "url"))
    for m in re.finditer(r"https?://([A-Za-z0-9_\-.]{12,})@", text):
        hits.append(Hit(m.start(1), m.end(1), "token", "url"))
    # v3.8: http(s)만 보던 것을 파일 공유·원격 스킴까지(v4dev `ftp://uploader:…@`, `smb://backup:…@` 미탐), 그리고 비밀번호
    # 안의 OCR 공백 한 칸(`busan 200#@files.internal`) — 공백 뒤 조각이 '@호스트'로 끝날 때만 잇는다
    for m in re.finditer(r"(?:https?|s?ftps?|smb|cifs|ssh|svn|git|wss?|ldaps?|rsync|davs?)://[\w.\-%]{1,40}:"
                         r"([^\s/\"'<>]+(?: [^\s/\"'<>@]{1,12}@[^\s/\"'<>]+)?)", text):
        rest = m.group(1)
        if "@" not in rest:
            # OCR이 '@'를 전부 'a'로 읽으면 `deploy:Summera547#apypi.internal`처럼 '@'가 없다. 포트(숫자)가 아니고
            # 숫자·영문이 섞인 비밀번호 모양 + 호스트 꼬리(`.internal`)가 있으면 넷로크 끝까지 가린다
            if not re.fullmatch(r"\d{1,5}", rest) and re.search(r"\d", rest) and re.search(r"[A-Za-z]", rest) \
                    and re.search(r"[^\w.\-]", rest) and re.search(r"\.[a-z]{2,}", rest):
                hits.append(Hit(m.start(1), m.end(1), "password", "url"))
            continue   # https://host:8080 — 포트
        cut = rest.rfind("@")
        host = rest[cut + 1:]
        # 마지막 '@' 뒤가 정상 호스트면 그 앞까지가 비밀번호, 아니면(`Summer@547#apypi.internal` — OCR이 '@'를 'a'로) 넷로크 끝까지
        pw_end = cut if re.fullmatch(r"[\w\-]+(?:\.[\w\-]+)+(?::\d+)?|localhost(?::\d+)?", host) else len(rest)
        pw = rest[:cut]
        if pw.lower() in ("pass", "password", "passwd", "secret", "pwd", "pw", "token", "xxx", "***") or "%20" in pw:
            continue   # 문서의 예시 `https://user:pass@host:port`
        if pw_end >= 4 and not re.fullmatch(r"\d+", rest[:pw_end]):
            hits.append(Hit(m.start(1), m.start(1) + pw_end, "password", "url"))

    # 5) 계정/비번 쌍: "admin / X", "계정 admin / X", "id: a / pw: b", "admin/X", "계정은 admin X"
    for m in re.finditer(r"(?:계\s?정\S{0,2}|(?<![A-Za-z0-9_])(?:account|login|credentials?|user(?:name)?|id))\s*[:=]?\s*"
                         r"([A-Za-z0-9_.\-@]{2,32})\s*/\s*", text, re.I):
        if re.search(r"://\S*$", text[:m.start(1)]):
            continue
        v = _value_at(text, m.end())
        if v and "/" not in text[v[0]:v[1]] and not text[v[0]:v[1]].startswith("${") \
                and _pw_shape(text[v[0]:v[1]]) and not _codeish(text[v[0]:v[1]]):
            hits.append(Hit(v[0], v[1], "password", "pair"))
    users = "|".join(map(re.escape, _USERNAMES))
    for m in re.finditer(rf"(?<![A-Za-z0-9_/.:@-])(?:{users})\s*/\s*(?=\S)", text, re.I):   # 한글에 붙은 계정명도 (OCR이 공백을 지운다)
        v = _value_at(text, m.end())
        val = text[v[0]:v[1]] if v else ""
        if not v:
            # v3.9: `admin / 8882`, `root/changeit` — 숫자뿐(4~8자리)·흔한 약한 단어. 경로(`admin/1234/edit`)는 아니다
            wv = _weak_token(text, m.end(), need_mark=True)
            wval = text[wv[0]:wv[1]] if wv else ""
            if wv and (re.fullmatch(r"\d{4,8}", wval) or wval.lower() in _COMMON_WEAK) and text[wv[1]:wv[1] + 1] not in ("/", ".", ":"):
                hits.append(Hit(wv[0], wv[1], "password", "pair"))
                continue
        # v3.2: 소문자+숫자(`admin/seoul422`)도 — 숫자 2개 이상·영문 3개 이상
        if not v:
            rv = re.match(r"[A-Za-z0-9]+(?=\s|$|[가-힣])", text[m.end():])
            if rv and _random_alpha(rv.group()):   # `admin/CCvDiXyvnxo` — 숫자 없는 생성 비밀번호 (v3.5)
                v, val = (m.end(), m.end() + rv.end()), rv.group()
        if v and "/" not in val and (_strong_pw(val) or _random_alpha(val) or (_pw_shape(val) and not _codeish(val)
                                                          and sum(c.isdigit() for c in val) >= 2 and sum(c.isalpha() for c in val) >= 3)):
            hits.append(Hit(v[0], v[1], "password", "pair"))
    for m in re.finditer(r"(?m)^(?=[^\n]*[가-힣])[^\n/]*?(?<![A-Za-z0-9_/.:@-])[A-Za-z][\w.\-]{1,24}(?: /\s?| ?/ )(?=\S)", text):
        # v3.9: 한글 메모 줄(`깃랩: jieun / Ncluyg&#Rv`, `와이파이 KT_GiGA_5G_2F / 값`). 경로·분수와 헷갈리지 않게 슬래시 한쪽에
        # 공백이 있어야 하고, 값은 길고(8자 이상) 숫자가 있거나 비밀번호 기호가 있어야 한다
        v = _value_at(text, m.end())
        val = text[v[0]:v[1]] if v else ""
        if v and "/" not in val and _pw_shape(val) and not _codeish(val) and not _URLISH.search(val) \
                and ((len(val) >= 8 and re.search(r"\d", val)) or re.search(r"[!@#$%^&*]", val)):
            hits.append(Hit(v[0], v[1], "password", "pair"))
    # 공백 쌍 `admin winter@1475#`: 명령어와 겹치는 계정명(git·app·www…)은 빼고, 값이 옵션(`--x`)이면 안 된다
    for m in re.finditer(r"(?<![\w/.:@-])(?:admin|root|administrator|superuser|sa|postgres|guest)[ \t]+(?=[^\s-])", text, re.I):
        v = _value_at(text, m.end())
        if v and _strong_pw(text[v[0]:v[1]]) and "/" not in text[v[0]:v[1]] and "--" not in text[v[0]:v[1]] \
                and not re.match(r"[A-Za-z_]\w*=", text[v[0]:v[1]]):   # `ADMIN PASSWORD=값`은 할당 규칙이 맡는다
            hits.append(Hit(v[0], v[1], "password", "pair"))
    for m in re.finditer(r"계\s?정\S{0,2}\s+([A-Za-z][\w.\-]{1,24})\s+(?=\S)", text):
        v = _value_at(text, m.end(), allow_space=True)   # OCR 공백 `ops01 bluesky _192#` (v3.5)
        if v and _pw_shape(text[v[0]:v[1]].replace(" ", "")):
            hits.append(Hit(v[0], v[1], "password", "pair"))

    # 6) .pgpass (host:port:db:user:password), SQL
    for m in re.finditer(r"(?m)^[ \t]*[\w.\-*]+:(?:\d{2,5}|\*):[\w.\-*]+:[\w.\-*@]+:(\S+)[ \t]*$", text):
        hits.append(Hit(m.start(1), m.end(1), "password", "pgpass"))
    # OCR이 `*`를 `:`·`.`로 읽어 칸이 늘어난 .pgpass (`10.0.3.17:5432::analytics:readonly:pw`) — 포트 칸이 있고 마지막 칸이 비밀번호 모양
    for m in re.finditer(r"(?m)^[ \t]*[\w.\-*]+(?:\. [\w.\-]+)?(?::[\w.\-*]*){2,6}: ?([^\s:]{6,})[ \t]*$", text):
        if re.search(r":\d{2,5}:", m.group()) and _pw_shape(m.group(1)) and m.group().count(":") >= 4:
            hits.append(Hit(m.start(1), m.end(1), "password", "pgpass"))
    # OCR이 글자를 끼우거나 공백을 지운다(`IDENTIFIED EBY '…'`, `IDENTIFIEDBY'…'`) — 따옴표 값이 뒤따르므로 느슨하게 (v3.11)
    for m in re.finditer(r"IDENT\w{3,7}\s*\w{0,2}BY\s*(?=['\"])", text, re.I):
        v = _value_at(text, m.end())
        if v:
            hits.append(Hit(v[0], v[1], "password", "sql"))
    hits += _sql_insert_hits(text)
    for m in re.finditer(r"\(\s*['\"]([\w.\-]{2,48})['\"]\s*,\s*['\"]([^'\"\n]{4,})['\"]", text):
        typ = match_keyword(m.group(1))
        val = m.group(2)
        if typ and not _PLACEHOLDER.match(val) and not _codeish(val) and (_pw_shape(val) or (len(val) >= 16 and _classes(val) >= 2)):
            hits.append(Hit(m.start(2), m.end(2), typ, "assign"))   # v3.2: PHP define('DB_PASSWORD', '…') 등
    for m in re.finditer(r"(?i)(?:^|[;&?\s\"'])(?:password|pwd)=([^\s;&\"']+)\n([^\s;&\"'<>]{2,})(?=[;&\"'\s]|$)", text):
        a, b = m.start(1), m.end(2)
        joined = text[a:b].replace("\n", "")
        if re.match(r"[+\-][A-Za-z_]|[A-Z][A-Z_]{2,}(?![a-z0-9])", m.group(2)):
            continue   # 다음 줄이 diff 줄(`+ADMIN`)·대문자 키 — 줄바꿈 꼬리가 아니다 (v3.4)
        if _pw_shape(joined) and re.search(r"\d", joined) and not _codeish(joined) and ")" not in m.group(1):
            hits.append(Hit(a, b, "password", "assign"))
    # REPL·콘솔: 키워드 키를 읽은 식 다음 줄에 출력된 따옴표 값 (`settings.DATABASES[...]["PASSWORD"]` ↵ `'…'`)
    for m in re.finditer(r"(?m)^.*?(?:\[[\"']([\w\- ]+)[\"']\]|\.([A-Za-z_]\w*)|getenv\([\"'](\w+)[\"']\))\s*\n\s*[\"'’]([^\"'\n]{6,}?)[\"'’]?\s*$",
                         text):
        key = next(g for g in m.groups()[:3] if g)
        typ = match_keyword(key.replace(" ", ""))
        val = m.group(4)
        if typ and not _PLACEHOLDER.match(val) and not _codeish(val) and (_pw_shape(val) or len(val) >= 16):
            hits.append(Hit(m.start(4), m.end(4), typ, "repl"))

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


_KO_UNIT = re.compile(r"\s?(?:자리|글자|자(?![가-힣])|년|월|일|회|개|번|분|초|시간|시(?![가-힣])|원|명|차|호|층|주|단계|%|퍼센트|이상|이하|미만|초과)")
_SPACED_KO = tuple(" ".join(k) for k in ("비밀번호", "패스워드", "비번", "암호", "토큰", "계정"))


def _squeeze_spaced_keyword(text: str):
    """터미널 전각 글자를 OCR이 '비 밀 번 호'·'비 번'·'계 정'으로 띄워 읽는다 → 붙인 텍스트와, 그 오프셋을 원문으로 되돌리는 함수."""
    if not any(k in text for k in _SPACED_KO):
        return text, (lambda p: p)
    pos_map: list[int] = []
    out: list[str] = []
    i = 0
    while i < len(text):
        k = next((k for k in _SPACED_KO if text.startswith(k, i)), None)
        if k:
            for c in range(0, len(k), 2):
                pos_map.append(i + c)
                out.append(text[i + c])
            i += len(k)
            continue
        pos_map.append(i)
        out.append(text[i])
        i += 1
    pos_map.append(len(text))
    return "".join(out), (lambda p: pos_map[min(p, len(pos_map) - 1)])


_SQL_INSERT = re.compile(r"INSERT\s+INTO\s+[\w.`\"]+\s*\(([^)]*)\)\s*VALUES\s*", re.I)
_SQL_ITEM = re.compile(r"'([^'\n]*)'|\"([^\"\n]*)\"|([^,\s'\"()]+)")


def _sql_insert_hits(text: str) -> list[Hit]:
    """INSERT INTO t (…, password, …) VALUES (…), (…) — password 열의 값. OCR이 쉼표를 흘려도 항목 순서로 센다."""
    hits = []
    for m in _SQL_INSERT.finditer(text):
        cols = [c.strip(" `\"") for c in re.split(r"[,\s]+", m.group(1)) if c.strip(" `\"")]   # OCR이 쉼표를 흘린다
        idx = next((i for i, c in enumerate(cols) if match_keyword(c) == "password"), None)
        if idx is None:
            continue
        pos = m.end()
        for t in re.finditer(r"\(([^()]*)\)", text[pos:pos + 4000]):
            items = list(_SQL_ITEM.finditer(t.group(1)))
            if len(items) > idx:
                it = items[idx]
                g = 1 if it.group(1) is not None else (2 if it.group(2) is not None else 3)
                a, b = pos + t.start(1) + it.start(g), pos + t.start(1) + it.end(g)
                if b - a >= 4:
                    hits.append(Hit(a, b, "password", "sql"))
            if text[pos + t.end():pos + t.end() + 2].strip().startswith(";"):
                break
    return hits


# ---- 2차원 자리: 좌표가 있는 블록에서 ----
def _line_geom(blocks: Sequence) -> list[tuple[int, object, int]]:
    return [(bi, ln, off) for bi, b in enumerate(blocks) for ln, off in zip(b.lines, b.line_offsets())]


def _char_x(ln, i: int) -> float:
    """줄 안 i번째 글자의 왼쪽 x."""
    if ln.char_boxes and i < len(ln.char_boxes):
        return ln.char_boxes[i][0]
    x, _, w, _ = ln.box
    return x + w * i / max(1, len(ln.text))


def _cw(ln) -> float:
    return ln.box[2] / max(1, len(ln.text))


# 라벨로 받지 않는 일반 머리글 단어 — 'Key'·'Value' 열 머리글
# 머리글 줄이 아니라 문장·버튼 줄에 나오는 말
_HEADER_STOP = frozenset({"the", "your", "a", "an", "to", "is", "are", "for", "and", "or", "of", "in", "on", "with", "reset", "enter",
                          "change", "forgot", "new", "old", "confirm", "current", "please", "now", "here", "sign", "show", "hide",
                          "set", "use", "this", "that", "must", "not", "no", "be", "if", "when", "click", "save", "update", "from"})
_GENERIC_LABEL = frozenset({"key", "keys", "value", "auth", "sig", "signature", "credential", "credentials", "csrf"})


_PARAM_TYPE = re.compile(r"(?:\s+(?:\*\s*)?(?:string|integer|boolean|number|object|array|required|optional|\((?:query|body|header|path|formData)\))"
                         r"(?:\(\$?\w+\))?)+\s*$", re.I)


def label_type(text: str) -> str | None:
    """라벨만 있는 줄이면 키워드 타입: 'SMTP Password', 'Client Secret', 'Bot User OAuth Token', '관리자 비밀번호', 'API 키'.

    값이 같은 줄에 있거나(`key: value`, `KEY=…`), 문장이거나(단어 6개 이상), 키워드가 끝 단어가 아니면 라벨이 아니다."""
    t = text.strip().rstrip(":*").strip()
    t = _PARAM_TYPE.sub("", t).rstrip(":* ").strip() or t   # `password string`, `token * required (query)` (v3.9)
    if not t or len(t) > 40 or re.search(r"[=|{}\[\]();]|:\s*\S|https?://", t):
        return None
    words = t.split()
    if len(words) > 5:
        return None
    if len(words) == 1 and re.fullmatch(r"[\w\-]+\.[A-Za-z]{1,5}", t):   # 파일 이름 `server.key`·`api_key.txt`는 라벨이 아니다
        return None
    if _HANGUL.search(t):
        t2 = t.replace(" ", "")
        for k, typ in KO_KEYWORDS.items():
            if t2.endswith(k) and (k != "키" or len(t2) >= 3):
                return typ
        return None
    last = words[-1]
    if _norm(last) in _GENERIC_LABEL and len(words) == 1:
        return None
    return match_keyword(last) or (match_keyword("".join(words[-2:])) if len(words) >= 2 else None)


def _first_value(ln, start: int = 0, loose: bool = False, weak: str = "") -> tuple[int, int] | None:
    """줄의 start부터 첫 값 토큰 (앞 공백 건너뜀). 라벨 옆·아래 칸 값으로 받을 만한 모양일 때만.
    loose: 비밀번호·시크릿 라벨 칸 — 숫자 없는 무작위 영문(`VfNEGNpxRUF`)도 받는다.
    weak: 비밀번호 전용 칸이면 약한 값도 받는다(v3.9). "cell" = 그 값이 줄의 나머지 전부일 때만(라벨 옆·아래 칸),
          "token" = 그 자리의 토큰 하나(표의 열 — OCR이 한 행의 칸들을 한 줄로 읽는다)."""
    v = _first_value_strict(ln, start, loose)
    if v or not weak:
        return v
    t = _pipe_norm(ln.text)
    s = start + (len(t[start:]) - len(t[start:].lstrip()))
    m = re.match(r"[=:]\s*", t[s:])
    if m:
        s += m.end()
    tm = re.match(r"[^\s|]+", t[s:])
    if not tm:
        return None
    val = tm.group().rstrip(",;")
    if weak == "cell" and t[s + tm.end():].strip(" |"):
        return None
    # 글자뿐인 단어는 흔한 약한 비밀번호일 때만 — 표의 옆 칸 값(`team`, `ops`)이 열이 밀려 비밀번호 칸 아래에 올 수 있다
    if not _weak_slot_value(val) or not (re.search(r"\d|[!@#$%^&*]", val) or val.lower() in _COMMON_WEAK):
        return None
    return s, s + len(val)


def _first_value_strict(ln, start: int = 0, loose: bool = False) -> tuple[int, int] | None:
    t = _pipe_norm(ln.text)
    s = start + (len(t[start:]) - len(t[start:].lstrip()))
    m = re.match(r"[=:]\s*", t[s:])
    if m:
        s += m.end()
    if loose:
        rm = re.match(r"[A-Za-z0-9]+(?=\s|$)", t[s:])
        if rm and _random_alpha(rm.group()):
            return s, s + rm.end()
        jm = re.match(r"(\S{3,})( \S{1,8})(?=\s*$)", t[s:])   # 칸 값 하나에 OCR 공백 하나 (v3.6)
        if jm and _pw_shape(jm.group(1) + jm.group(2)[1:]) and re.search(r"\d", jm.group()) and not _codeish(jm.group(1)) \
                and re.search(r"[^A-Za-z_]", jm.group(1)):   # 식별자 + 숫자(`allocated_storage 50`)는 아니다
            return s, s + jm.end()
    v = _value_at(t, s)
    if not v:
        return None
    val = t[v[0]:v[1]]
    if "=" in val or val[-1] in ":." or not (re.search(r"\d", val) or (len(val) >= 16 and _classes(val) >= 3)):
        return None   # 문서·코드 줄(`capture_output=True`, `parameters:`, `INVALID_INTERVAL`)은 라벨 아래 값이 아니다
    return v if _secretish(val) else None


def _pipe_norm(text: str) -> str:
    """터미널 표 줄에서 OCR이 '|'를 'I'로 읽은 칸 구분자를 되돌린다(길이 보존). 표 줄 = '|' 또는 'I '로 시작."""
    if not re.match(r"\s*(?:\||I )", text):
        return text
    return re.sub(r"(?:(?<=^)|(?<=\s))I(?=\s|$)", "|", text)


def find_layout_candidates(blocks: Sequence) -> list[Span]:
    lines = _line_geom(blocks)
    spans: list[Span] = []
    seen: set[tuple[int, int, int]] = set()

    def add(bi: int, off: int, v: tuple[int, int], typ: str, rule: str) -> None:
        key = (bi, off + v[0], off + v[1])
        if key not in seen:
            seen.add(key)
            spans.append(Span(block=bi, start=off + v[0], end=off + v[1], type=typ, confidence=0.7, source="rule",
                              rule_id=rule))

    for k, (bi, ln, off) in enumerate(lines):
        typ = label_type(ln.text)
        if typ:
            x, y, w, h = ln.box
            cw = _cw(ln)
            # (a) 오른쪽 칸: 같은 행, 오른쪽 40글자 안의 가장 가까운 조각
            right = sorted((l2.box[0], j) for j, (_, l2, _) in enumerate(lines)
                           if l2 is not ln and x + w - cw < l2.box[0] <= x + w + 40 * cw
                           and min(y + h, l2.box[1] + l2.box[3]) - max(y, l2.box[1]) > 0.5 * min(h, l2.box[3]))
            loose = typ in ("password", "api_key")
            weak_cell = "cell" if typ == "password" and len(ln.text.split()) <= 2 else ""
            if right:
                bj, l2, off2 = lines[right[0][1]]
                v = _first_value(l2, loose=loose, weak=weak_cell)
                if v:
                    add(bj, off2, v, typ, "layout-right")
            # (b)(c) 아래 칸 · 같은 열의 아래 행들
            below = sorted((l2.box[1], j) for j, (_, l2, _) in enumerate(lines)
                           if l2.box[1] > y + 0.5 * h and abs(l2.box[0] - x) <= 2.5 * cw)
            prev_bottom, first, skipped = y + h, True, False
            for y2, j in below:
                bj, l2, off2 = lines[j]
                h2 = l2.box[3]
                if y2 - prev_bottom > 2.6 * max(h, h2) or label_type(l2.text):
                    break
                v = _first_value(l2, loose=loose, weak=weak_cell)
                if v is None:
                    # OCR이 깨뜨린 첫 행(`$**N%ODyi jgR` — 기호가 섞이고 한글 없음) 하나는 건너뛰고 열을 계속 본다 (v2 dev browser_076)
                    if first and not skipped and loose and re.search(r"[!#$%^&*@]", l2.text) and not _HANGUL.search(l2.text):
                        skipped = True
                        prev_bottom = y2 + h2
                        continue
                    if first:
                        break
                else:
                    add(bj, off2, v, typ, "layout-below" if first else "layout-col")
                    first = False
                prev_bottom = y2 + h2
        # (d) 터미널 `|` 표: 머리글 칸이 키워드인 열
        head = _pipe_norm(ln.text)
        if head.count("|") >= 2:
            cells = head.split("|")
            col = next((i for i, c in enumerate(cells) if c.strip() and label_type(c)), None)
            if col is not None:
                ctyp = label_type(cells[col])
                for bj, l2, off2 in lines[k + 1:k + 60]:
                    if bj != bi:
                        break
                    row = _pipe_norm(l2.text)
                    if row.count("|") < 2 or set(row.strip()) <= set("+-|= "):
                        continue
                    c2 = row.split("|")
                    if len(c2) <= col:
                        continue
                    a = sum(len(c) + 1 for c in c2[:col])
                    v = _first_value(l2, a, loose=ctyp == "password", weak="token" if ctyp == "password" else "")
                    if v and v[1] <= a + len(c2[col]):
                        add(bj, off2, v, ctyp, "layout-pipe")
        # (e) 머리글 줄 안의 키워드 단어 x 구간 → 아래 줄들(다른 블록 포함)의 같은 x 값.
        #     머리글 줄은 표처럼 생겨야 한다: `|`로 나뉘거나 2칸 이상 공백으로 나뉜 칸이 2개 이상, 할당(`=`, `: 값`)이 없다
        #     (일반 줄의 키워드로 아래 줄의 `21%21GB`·`#state`를 잡던 문제, 실화면 dev 변형 평가 2026-10-27)
        cells = [c for c in re.split(r"\s*\|\s*|\s{2,}", ln.text.strip()) if c]
        table_header = (2 <= len(cells) <= 10 and not re.search(r"=|:\s*\S", ln.text) and len(ln.text.split()) <= 12
                        and all(len(c) <= 30 and len(c.split()) <= 4 for c in cells)
                        and ln.text.rstrip()[-1:] not in ".:,;")   # 산문(두 칸 띄운 문장)은 표 머리글이 아니다
        words = ln.text.split()
        if not table_header and 3 <= len(words) <= 8 and all(len(w) <= 8 for w in words) \
                and not re.search(r"[=:;,.!?(){}\[\]]", ln.text) and sum(bool(_HANGUL.search(w)) for w in words) >= len(words) - 1:
            table_header = True   # OCR이 칸 사이를 공백 하나로 읽은 한글 머리글 줄 `서버 용도 아이디 비밀번호` (v3.6)
        if not table_header and 3 <= len(words) <= 8 and all(re.fullmatch(r"[A-Za-z][A-Za-z_]{0,15}", w) for w in words) \
                and not any(w.lower() in _HEADER_STOP for w in words) \
                and (ln.text == ln.text.lower() or all(w[0].isupper() for w in words)):
            table_header = True   # 영문 열 이름 줄 `id username password api_token` — DB 관리 화면·노트북 표 (v3.9)
        for wm in (re.finditer(r"[A-Za-z][A-Za-z_\-]{2,}|[가-힣]{2,}", ln.text) if table_header else ()):
            wtyp = label_type(wm.group())
            if not wtyp or (wm.start() == len(ln.text) - len(ln.text.lstrip()) and wm.end() >= len(ln.text.rstrip(" :*"))):
                continue   # 줄 전체가 라벨이면 (a)~(c)가 맡는다
            if re.match(r"\s*[=:]", ln.text[wm.end():]) or re.search(r"[=:]\s*$", ln.text[:wm.start()]):
                continue   # key: value 줄의 키워드는 머리글이 아니다
            x0 = _char_x(ln, wm.start())
            x1 = _char_x(ln, wm.end() - 1) + _cw(ln)
            cw = _cw(ln)
            y, h = ln.box[1], ln.box[3]
            prev_bottom = y + h
            # 다른 머리글 칸들의 x 구간 — 약한 값은 그 행이 표의 행일 때만 받는다(같은 높이에 다른 칸 아래 값이 하나 이상)
            others = [(_char_x(ln, o.start()), _char_x(ln, o.end() - 1) + cw) for o in re.finditer(r"\S+", ln.text) if o.start() != wm.start()]

            def table_row(l2) -> bool:
                y2, h2 = l2.box[1], l2.box[3]
                for _, l3, _ in lines:
                    if min(y2 + h2, l3.box[1] + l3.box[3]) - max(y2, l3.box[1]) <= 0.5 * min(h2, l3.box[3]):
                        continue
                    for t3 in re.finditer(r"\S+", l3.text):
                        x3 = _char_x(l3, t3.start())
                        if any(a - 1.5 * cw <= x3 <= b for a, b in others):
                            return True
                return False

            for y2, j in sorted((l2.box[1], j) for j, (_, l2, _) in enumerate(lines) if l2.box[1] > y + 0.5 * h):
                bj, l2, off2 = lines[j]
                if y2 - prev_bottom > 2.6 * max(h, l2.box[3]):
                    break
                for tm in re.finditer(r"\S+", l2.text):
                    if x0 - 1.5 * cw <= _char_x(l2, tm.start()) <= x1:
                        v = _first_value(l2, tm.start())
                        if not (v and v[0] == tm.start()) and wtyp == "password" and table_row(l2):
                            v = _first_value(l2, tm.start(), weak="token")
                        if v and v[0] == tm.start():
                            add(bj, off2, v, wtyp, "layout-colx")
                        break
                prev_bottom = max(prev_bottom, y2 + l2.box[3])
        # (h) 머리글 칸이 칸마다 따로 읽힌 표(v3.9): 이 줄은 라벨 한 칸(`pw`, `password`)이고 같은 높이에 다른 짧은 칸이 둘 이상 있다.
        #     아래 줄들에서 이 칸의 x 구간에 시작하는 토큰을 값으로 본다 — (b)(c)는 줄의 시작 x만 봐서, OCR이 한 행을 한 줄로 읽으면
        #     (`2 minsu.kim changeit`) 못 찾았다 (개발용 화면 dbadmin-users)
        if typ and len(ln.text.split()) <= 2:
            x, y, w, h = ln.box
            cw = _cw(ln)
            head_cells = [(l3.box[0], l3.box[0] + l3.box[2]) for _, l3, _ in lines
                          if l3 is not ln and len(l3.text) <= 30 and len(l3.text.split()) <= 3
                          and min(y + h, l3.box[1] + l3.box[3]) - max(y, l3.box[1]) > 0.5 * min(h, l3.box[3])]
            prev_bottom = y + h
            for y2, j in (sorted((l2.box[1], j) for j, (_, l2, _) in enumerate(lines) if l2.box[1] > y + 0.5 * h)
                          if len(head_cells) >= 2 else ()):
                bj, l2, off2 = lines[j]
                if y2 - prev_bottom > 2.6 * max(h, l2.box[3]):
                    break
                for tm in re.finditer(r"\S+", l2.text):
                    if x - 1.5 * cw <= _char_x(l2, tm.start()) <= x + w:
                        v = _first_value(l2, tm.start(), loose=typ in ("password", "api_key"))
                        if not (v and v[0] == tm.start()) and typ == "password":
                            v = _first_value(l2, tm.start(), weak="token")
                        if v and v[0] == tm.start():
                            add(bj, off2, v, typ, "layout-colx")
                        break
                prev_bottom = max(prev_bottom, y2 + l2.box[3])
        # (g) SQL INSERT 머리글 줄과 값 튜플 줄이 다른 블록으로 나뉜 경우(들여쓴 튜플) — 머리글의 password 열 순번으로
        #     아래 튜플 줄들의 값을 고른다. OCR이 쉼표·따옴표를 흘려도 토큰 순서로 센다 (v2 test ide_076, v3.5)
        sm = _SQL_HEAD.search(ln.text)
        if sm:
            cols = [c.strip(" `\"") for c in re.split(r"[,\s]+", sm.group(1)) if c.strip(" `\"")]
            idx = next((i for i, c in enumerate(cols) if match_keyword(c) == "password"), None)
            if idx is not None:
                y, h = ln.box[1], ln.box[3]
                prev_bottom = y + h
                for y2, j in sorted((l2.box[1], j) for j, (_, l2, _) in enumerate(lines) if l2.box[1] > y + 0.5 * h):
                    bj, l2, off2 = lines[j]
                    tm = re.match(r"\s*(?:\d{1,4}\s+)?\(", l2.text)
                    if y2 - prev_bottom > 2.6 * max(h, l2.box[3]) or not tm:
                        break
                    toks = [(t.start(), t.end()) for t in re.finditer(r"[^(),'\"\s]+", l2.text[tm.end():])]
                    if len(toks) > idx:
                        a, b = toks[idx][0] + tm.end(), toks[idx][1] + tm.end()
                        val = l2.text[a:b]
                        if (_pw_shape(val) or _random_alpha(val)) and not _codeish(val):
                            add(bj, off2, (a, b), "password", "layout-sql")
                    prev_bottom = y2 + l2.box[3]
                    if l2.text.rstrip().endswith(";"):
                        break
        # (f) REPL·콘솔 출력: 키워드 키를 읽는 식 바로 아래 줄의 따옴표 값. OCR이 출력 줄을 다른 블록으로 나누면(들여쓰기가
        #     달라서) 블록 안 규칙(struct-repl)이 못 본다 — v2 test terminal_079 `["PASSwORD"]` ↵ `'rocket-violet-41-falcon`
        km = _REPL_KEY.search(ln.text)
        rtyp = match_keyword(next(g for g in km.groups() if g).replace(" ", "")) if km else None
        if rtyp:
            x, y, w, h = ln.box
            below = sorted((l2.box[1], j) for j, (_, l2, _) in enumerate(lines)
                           if y + 0.5 * h < l2.box[1] <= y + 1.8 * h and l2.box[0] < x + 0.5 * w)
            if below:
                bj, l2, off2 = lines[below[0][1]]
                om = re.fullmatch(r"\s*[\"'’]([^\"'\s]{6,}?)[\"'’]?\s*", l2.text)
                if om and not _PLACEHOLDER.match(om.group(1)) and not _codeish(om.group(1)) \
                        and (_pw_shape(om.group(1)) or len(om.group(1)) >= 16):
                    add(bj, off2, om.span(1), rtyp, "layout-repl")
    return spans


_SQL_HEAD = re.compile(r"INSERT\s+INTO\s+[\w.`\"]+\s*\(([^)]*)\)\s*VALUES\s*$", re.I)
_REPL_KEY = re.compile(r"(?:\[[\"']([\w\- ]+)[\"']\]|\.([A-Za-z_]\w*)|getenv\([\"'](\w+)[\"']\))\s*$")


# ---- 이웃 블록 문맥: 앞 말풍선의 비밀번호 언급 → 이 블록의 뚜렷한 비밀번호 모양 값 ----
_PW_MENTION_KO = re.compile(r"비\s?밀\s?번\s?호|비번|암호|패스워드")
_PW_MENTION_EN = re.compile(r"\b(?:password|passwd|passcode|pw)\b", re.I)
_CODE_SYMBOL = re.compile(r"[=:{}()\[\];<>$]|\w\.\w+\(")


def _human_pw_mention(text: str) -> bool:
    """사람이 쓴 문장 속 비밀번호 언급. 코드 속 `password` 변수(기호가 있는 줄)는 제외."""
    for line in text.split("\n"):
        if _PW_MENTION_KO.search(line):
            return True
        if _PW_MENTION_EN.search(line) and not _CODE_SYMBOL.search(line) and len(line.split()) >= 2:
            return True
    return False


def _block_box(b) -> tuple[float, float, float, float, float]:
    x0 = min(l.box[0] for l in b.lines)
    y0 = min(l.box[1] for l in b.lines)
    x1 = max(l.box[0] + l.box[2] for l in b.lines)
    y1 = max(l.box[1] + l.box[3] for l in b.lines)
    lh = sorted(l.box[3] for l in b.lines)[len(b.lines) // 2]
    return x0, y0, x1, y1, lh


_HANGUL_GLUED = re.compile(r"(?<=[가-힣])[A-Za-z0-9!@#$%^&*_+=.\-]{6,}(?![A-Za-z0-9])|(?<![A-Za-z0-9])[A-Za-z0-9!@#$%^&*_+=.\-]{6,}(?=[가-힣])")


def _hangul_glued_pw(v: str) -> bool:
    v = v.rstrip(".,")
    if re.fullmatch(r"[0-9a-f]{6,40}", v):
        return False   # 한글에 붙은 커밋 해시 `배포10a9e81c` (v3.6)
    return (_strong_pw(v) or (_pw_shape(v) and not _codeish(v) and sum(c.isdigit() for c in v) >= 2
                              and sum(c.isalpha() for c in v) >= 3 and len(v) >= 8))


_CODE_MARK = re.compile(r"[=;{}()\[\]<>]|^\s*(?:#|//|/\*|\*|\$\s|>>>|\.\.\.)|::|->|=>")
_URLISH = re.compile(r"(?i)^[a-z][a-z0-9+.\-]*://|^www\.|@[a-z0-9-]+\.[a-z]{2,}|/|\\")
_CHAT_TOKEN = re.compile(r"[^\s\"'`()\[\]{}<>,;가-힣ㄱ-ㅎㅏ-ㅣ]{6,64}")


def _ko_sentence(s: str) -> bool:
    """사람이 쓴 한글 문장 줄: 한글 2자 이상, 코드 기호 없음."""
    return len(_HANGUL.findall(s)) >= 2 and not _CODE_MARK.search(s)


_HASH_PREFIX = re.compile(r"(?i)^(?:sha\d*|md5|h1|hl|blake2?b?|sha512-)[:\-]")


# 이름·식별자를 알려 주는 문장의 단서. 같은 줄에 비밀번호 언급이 없을 때만 ctx-chat을 끈다
_NAME_CONTEXT = re.compile(r"레포|저장소|브랜치|아이디|닉네임|계정명|와이파이|(?<![A-Za-z])(?:repo|branch|ID|SSID|wi-?fi|username)(?![A-Za-z])",
                           re.I)


def _chat_pw(v: str) -> bool:
    v = v.rstrip(".,:!?~")  # 문장 끝 부호는 떼고 본다 (값 자체의 !·? 는 _strong_pw가 다시 본다)
    return len(v) >= 6 and _strong_pw(v) and not _URLISH.search(v) and not _HASH_PREFIX.search(v)


def find_chat_lone_candidates(blocks: Sequence) -> list[Span]:
    """v3.7 (2026-10-28): 대화 줄에서는 키워드 없이도 비밀번호 모양 값을 후보로 올린다.

    - 한글 문장 줄(`비번 바뀜 summer940!!이야`)의 비밀번호 모양 단어
    - 단어 하나뿐인 줄(값만 보낸 말풍선 `summer940!!`)인데 바로 위나 아래 줄이 한글 문장
    코드·설정 줄에는 켜지지 않는다: 코드에는 `load_pt2`·`0xFBF0` 같은 비밀번호 모양 토큰이 흔해서(오픈소스 3만 줄에서
    1,000줄당 45개), 주변이 한글 대화일 때만 쓴다. 측정(텍스트): KDPII 대화 4,891문장 오탐 1, 오픈소스 약 700만 줄 오탐 0.
    블록이 아니라 줄 단위로 위·아래를 본다 — OCR이 같은 쪽 말풍선 여러 개를 한 블록으로 묶을 수 있다.
    """
    rows = []   # (block, line, offset in block text)
    for bi, b in enumerate(blocks):
        for ln, off in zip(b.lines, b.line_offsets()):
            rows.append((bi, ln, off))
    spans: list[Span] = []
    for bi, ln, off in rows:
        text = ln.text
        x, y, w, h = ln.box
        if _NAME_CONTEXT.search(text) and not _human_pw_mention(text):
            continue   # v3.8: `레포 이름 team-api2024`, `카페 와이파이는 KT_GiGA_5G_2F` — 이름을 알려 주는 문장 (v4dev·pii_dev 함정 값)
        if _ko_sentence(text):
            ok = True
        elif len(text.split()) == 1:
            ok = False
            for d in (-1, 1):   # 가장 가까운 위 줄·아래 줄 (세로 3줄 높이 안, 가로로 너무 먼 다른 창은 제외)
                near = None
                for bj, other, _ in rows:
                    ox, oy, ow, oh = other.box
                    gap = (y - (oy + oh)) if d < 0 else (oy - (y + h))
                    hgap = max(ox - (x + w), x - (ox + ow), 0)
                    if other is ln or gap < -0.3 * h or gap > 3 * max(h, oh) or hgap > 25 * h:
                        continue
                    if near is None or gap < near[0]:
                        near = (gap, other)
                if near and _ko_sentence(near[1].text):
                    ok = True
                    break
        else:
            ok = False
        if not ok:
            continue
        for m in _CHAT_TOKEN.finditer(text):
            # OCR이 앞 문장 끝 부호를 붙여 읽는다(`맞죠?64cb6ae9-d`, `알지?serenity73`) → 앞의 ? . , ~ 는 떼고 본다.
            # 끝의 !·?는 비밀번호일 수 있어 가리는 범위에 남기고, 문장 마침표·쉼표만 뗀다
            lead = len(m.group()) - len(m.group().lstrip("?.,~"))
            v = m.group()[lead:].rstrip(".,")
            if _chat_pw(v):
                s = off + m.start() + lead
                spans.append(Span(block=bi, start=s, end=s + len(v), type="password",
                                  confidence=0.6, source="rule", rule_id="ctx-chat"))
    return spans


def _lower_pw(v: str) -> bool:
    """사람이 정한 소문자+숫자 비밀번호(`panda7137`, `tiger1041`). 아이디와 모양이 같아서 질문 바로 뒤에서만 쓴다."""
    return (6 <= len(v) <= 32 and bool(re.fullmatch(r"[a-z0-9_.!@#$%^&*-]+", v))
            and sum(c.isdigit() for c in v) >= 2 and sum(c.isalpha() for c in v) >= 3
            and not re.fullmatch(r"[0-9a-f]+(?:-[0-9a-f]+)*-?", v) and not _codeish(v) and not _URLISH.search(v))
    # 하이픈 낀 16진수는 UUID·커밋 조각(`bfed9cb9-bc7`, v2 dev browser_083 — 위에 비밀번호 언급이 있는 시크릿 없는 화면)


def find_chat_answer_candidates(blocks: Sequence) -> list[Span]:
    """v3.8 (2026-11-02): 질문에 대한 답 말풍선. 값 하나뿐인 줄이고, 위쪽 가까운 줄 5개 중에 사람이 쓴 비밀번호 언급
    (`와이파이 비번 뭐였지?`, `what's the pw for the jump host`)이 있으면 소문자+숫자 값도 비밀번호 후보로 올린다.
    ctx-chat은 단서 없이 켜지므로 뚜렷한 모양만 보고, ctx-neighbor는 블록이 가로로 겹쳐야 해서 좌우로 엇갈린 말풍선·
    한글 없는 영문 대화에서 돌지 않았다(v4dev kakao·slack 미탐). 여기서는 줄 단위로 위만 본다. 아이디만 보낸 줄(`genesis602`)은
    위에 비밀번호 언급이 없으면 켜지지 않는다.
    """
    rows = [(bi, ln, off) for bi, b in enumerate(blocks) for ln, off in zip(b.lines, b.line_offsets())]
    spans: list[Span] = []
    for bi, ln, off in rows:
        token = ln.text.strip()
        if len(token.split()) != 1:
            continue
        v = token.rstrip(".,~")
        # v3.9: 답 말풍선의 숫자뿐(`161281`)·숫자 없는 생성 값(`OaLkfVsNF%o`)도 — 위에 비밀번호 질문이 있을 때만 켜지는 자리다.
        # 사전 단어(`admin`)는 받지 않는다: 폼의 아이디 칸 값이 혼자 한 줄일 때가 많다(v2 dev browser_048·132 오탐)
        weak = _weak_slot_value(v) and (bool(re.fullmatch(r"\d{4,8}", v)) or _random_alpha(v)
                                       or (len(v) >= 8 and re.search(r"[!@#$%^&*]", v) and re.search(r"[a-z]", v)
                                           and re.search(r"[A-Z]", v) and not _URLISH.search(v)))
        if not (_lower_pw(v) or _chat_pw(v) or weak):
            continue
        x, y, w, h = ln.box
        above = []
        for _, other, _ in rows:
            ox, oy, ow, oh = other.box
            gap = y - (oy + oh)
            hgap = max(ox - (x + w), x - (ox + ow), 0)
            # 카톡은 질문(왼쪽)과 답(오른쪽) 말풍선이 화면 양 끝이라 가로로 멀다(v4dev kakao: 720px = 줄 높이 28배)
            if other is ln or gap < -0.3 * h or gap > 8 * max(h, oh) or hgap > 40 * h:
                continue
            above.append((gap, other.text))
        # Slack은 말풍선마다 `이름 시각` 줄이 끼어 질문이 위로 4번째 줄이 된다 → 가까운 5줄
        if any(_human_pw_mention(t) for _, t in sorted(above)[:5]):
            s = off + ln.text.index(token)
            spans.append(Span(block=bi, start=s, end=s + len(v), type="password", confidence=0.6, source="rule",
                              rule_id="ctx-answer"))
    return spans


def find_neighbor_context_candidates(blocks: Sequence) -> list[Span]:
    """이웃 = 가로로 겹치고 6줄 높이 안의 위쪽 블록 가까운 2개. 화면 전체를 한 맥락으로 합치지 않는다(사이드바·로그의 키워드가
    아무 토큰에 붙는다)."""
    boxes = [_block_box(b) for b in blocks]
    spans: list[Span] = []
    for bi, b in enumerate(blocks):
        text = b.text
        if _PW_MENTION_KO.search(text) or _PW_MENTION_EN.search(text):
            continue   # 같은 블록 안의 키워드는 구조 후보(korean·assign)가 맡는다
        x0, y0, x1, y1, lh = boxes[bi]
        above = []
        for aj, (ax0, ay0, ax1, ay1, alh) in enumerate(boxes):
            if aj == bi or ay1 > y0 + 0.3 * lh or min(x1, ax1) - max(x0, ax0) <= 0:
                continue
            gap = y0 - ay1
            if gap <= 6 * max(lh, alh):
                above.append((gap, aj))
        if not any(_human_pw_mention(blocks[aj].text) for _, aj in sorted(above)[:2]):
            continue
        for tm in re.finditer(r"[^\s\"'`]+", text):
            v = _value_at(text, tm.start())
            if v and _strong_pw(text[v[0]:v[1]]):
                spans.append(Span(block=bi, start=v[0], end=v[1], type="password", confidence=0.6, source="rule",
                                  rule_id="ctx-neighbor"))
        for gm in _HANGUL_GLUED.finditer(text):   # v3.2: 한글 문장에 붙은 값 — 한글 자판 비밀번호(소문자+숫자)도
            val = gm.group()
            if _hangul_glued_pw(val) and not any(s.block == bi and s.start <= gm.start() < s.end for s in spans):
                spans.append(Span(block=bi, start=gm.start(), end=gm.end(), type="password", confidence=0.6, source="rule",
                                  rule_id="ctx-neighbor"))
    return spans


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
