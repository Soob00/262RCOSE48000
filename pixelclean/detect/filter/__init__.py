"""Stage 2 오탐 필터: 후보를 genuine / placeholder / irrelevant 로 나눈다.

LightGBM 모델 파일이 있으면 그것을, 없으면 같은 피처 위의 휴리스틱을 쓴다(데이터 승인 전에도 파이프라인이 돌도록).
"""
from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path

from pixelclean.config.presets import threshold
from pixelclean.detect.filter.features import FEATURE_NAMES, extract
from pixelclean.detect.rules import pem_ranges
from pixelclean.schema import SECRET_TYPES, Span

LABELS = ("genuine", "placeholder", "irrelevant")
# 기본 경로는 저장소 루트 기준(이 파일에서 세 단계 위). 실행 폴더 기준이던 때는 다른 폴더에서 서버·평가를 띄우면 판별기 없이 조용히
# 휴리스틱으로 돌았다 — 11-24 레드팀 첫 실행이 그래서 무효였고, v3.13을 다른 폴더에서 돌리면 레드팀 R1 오탐이 2.2% → 14.3%였다.
# 환경변수로 준 경로는 그대로 쓴다 (rules-v3.13.1)
_REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_MODEL = Path(os.environ.get("PIXELCLEAN_STAGE2_MODEL") or _REPO_ROOT / "models" / "stage2_lgbm.txt")
# cross-encoder(detect/filter/cross.py)가 있으면 P(genuine)은 그쪽이 내고, placeholder/irrelevant 구분만 LightGBM이 한다.
# MSR test F1 0.914 vs LightGBM 0.849 (2026-10-11). CPU에서는 후보당 수십 ms라 기본은 꺼 둔다.
CROSS_MODEL = os.environ.get("PIXELCLEAN_STAGE2_CROSS")

_PLACEHOLDER_PII = re.compile(
    r"@(?:example|test|sample|domain)\.|^0?10[-\s.]?(?:0000|1234|1111|xxxx)[-\s.]?(?:0000|5678|1111|xxxx)$"
    r"|^0{6}-?0{7}$|^1234[-\s]?5678[-\s]?9012[-\s]?3456$", re.I)

# 판별기가 볼 수 없는 증거로 잡힌 후보는 "예시 값인지"만 본다(공급자 규칙과 같은 면제 경로).
#  - layout-*·ctx-neighbor·ctx-chat: 근거(위 라벨·열 머리글·앞 말풍선·주변 대화 줄)가 블록 밖에 있다. 판별기는 같은 줄 앞 64자만 본다.
#  - 비밀번호 전용 자리(flag·pair·pgpass·sql·korean·space)의 password: 판별기 학습 데이터에 이 자리가 거의 없어 해시로 뒤집었다.
#    값이 비밀번호 모양일 때만 면제한다(무시크릿 텍스트에서 URL 경로가 면제로 통과하던 문제, 2026-10-25).
_PW_SLOTS = ("struct-flag", "struct-pair", "struct-pgpass", "struct-sql", "struct-korean", "struct-space", "struct-url",
             "struct-repl")   # REPL·콘솔 출력: 키워드 키를 읽은 식 다음 줄의 따옴표 값 (v3.3)
# 모양만으로 예시 값이 확실한 것: X·*·• 8개 이상 연속, <...>, ${...}, {{...}}, %VAR%
_HARD_PLACEHOLDER = re.compile(r"(?i:x{8,})|\*{6,}|•{4,}|^<[^<>]{2,40}>$|^\$\{[^}]+\}$|^\{\{[^}]+\}\}$|^%[A-Za-z_]+%$")


# 비밀번호 자리는 마지막 '@'까지 — 비밀번호 속 '@'(`abrock:Admin@1071*@cache.svc`)에서 끊으면 'Admin'을 예시 값으로 봤다 (2026-10-28)
# 쌍점 뒤 공백도 받는다 — OCR 공백 관용 꼴(`user: password@localhost`)이 예시값 판정을 비켜 가지 않게 (v3.10)
_CONN_USERINFO = re.compile(r"://([^\s:/@]*)\s?:\s?(\S*)@")
_PLACEHOLDER_PW = frozenset({"password", "passwd", "pass", "pwd", "secret", "changeme", "example", "test", "user", "admin",
                             "your_password", "yourpassword", "mypassword", "pw", "xxx", "***", "<password>", "[password]"})


# 룰북 v3.8.1 D2: 단어형 비밀번호를 예시값으로 봐도 되는 호스트 — 로컬·example.*·템플릿 자리. 문서 예시의 글자 그대로인
# `host`·`hostname`(`https://user:pass@host:port/path`)도 템플릿 자리로 본다. 사설 IP·`.internal`·compose 서비스명(`db`)은 운영이다
_EXAMPLE_HOST = re.compile(r"localhost|127\.0\.0\.1|\[?::1\]?|(?:[\w\-]+\.)*example(?:\.[a-z]{2,})+|<[^<>]+>|\$\{[^}]+\}|"
                           r"\{\{[^}]+\}\}|host(?:name)?|your[\w\-.]*", re.I)


def _placeholder_conn(cand: str) -> bool:
    """문서·예제의 접속 문자열 — 비밀번호 자리가 템플릿 표시(`<password>`·`${PW}`·`***`)면 호스트와 무관하게, 단어형 예시
    값(`password`·`admin`·`changeme`)이면 호스트가 로컬·예시일 때만 예시값(D2). `root:admin@prod-db.internal`은 가린다."""
    cand = re.sub(r"[:;] //", "://", cand, count=1)   # 스킴 쌍점 뒤 OCR 공백 `postgres: //` (v3.10)
    m = _CONN_USERINFO.search(cand)
    if not m:
        # OCR이 '@'를 a·0으로 읽었다(`user:passwordalocalhost:5432`, 실화면 dev terminal_041) — 로컬 호스트 앞을 비밀번호로 본다
        m = re.search(r"://[^\s:/@]*:(\S+?)[a0]?(?:localhost|127\.0\.0\.1)(?=[:/]|$)", cand, re.I)
        return bool(m) and m.group(1).lower() in _PLACEHOLDER_PW
    pw = m.group(2).lower()
    if re.fullmatch(r"<[^>]+>|\[[^\]]+\]|\$\{?\w+\}?|\*+|x{3,}|%\w+%|\{\{.*\}\}", pw):
        return True
    host = re.match(r"\s?(\[[^\]]*\]|[^\s:/?#]*)", cand[m.end():]).group(1)
    return pw in _PLACEHOLDER_PW and bool(_EXAMPLE_HOST.fullmatch(host))


# 값 자체에 예시 흔적이 있는가: 예시 단어·연속 문자·반복
_PLACEHOLDERISH = re.compile(r"example|sample|dummy|test|demo|changeme|pass(?:wor)?d?|secret|your|my[_\-]?|xxx|1234|abcd|qwer|"
                             r"foo|bar|placeholder|redacted|todo|insert|replace|default|(.)\1{3,}", re.I)


def _markup_like(v: str) -> bool:
    """기호가 있어도 비밀번호가 아닌 것: 마크다운 강조 `*solely*`, 색상 `#d0d0d0`, 포맷 문자열 `%s/PKG-INFO`·`{}`,
    대소문자·숫자 없이 소문자+기호뿐인 단어 (시크릿 없는 코드 코퍼스 오탐, 2026-10-28)."""
    return bool(re.fullmatch(r"[*_~`]+[\w\-]+[*_~`]+|#[0-9a-fA-F]{3,8}", v) or re.search(r"%[sdr(]|\{\}", v)) \
        or not (re.search(r"\d", v) or (re.search(r"[a-z]", v) and re.search(r"[A-Z]", v)))


def _contaminated_placeholder(sp: Span, cand: str) -> bool:
    """키워드 자리(`<PASSWORD>값`, `password: 값`)의 비밀번호를 판별기가 placeholder로 볼 때, 그 근거가 값이 아니라 주변이면
    (`${DB_PASSWORD}`가 윗줄에 있는 XML — v2 test terminal_066) 뒤집지 않는다. 값이 3종 이상 문자로 된 비밀번호 모양이고
    예시 흔적이 없을 때만 (2026-10-28)."""
    from pixelclean.detect.rules.structural import _classes, _pw_shape
    v = cand.strip("\"'`")
    return (sp.type in ("password", "token", "api_key") and sp.rule_id in ("struct-assign", "struct-label", "struct-space", "struct-header")
            and _pw_shape(v) and _classes(v) >= 3 and not _PLACEHOLDERISH.search(v) and not _markup_like(v)
            and not re.search(r"[\[({<]", v))   # 코드 식 조각(`token=sTAGING["token"]`의 'sTAGING[')은 아니다


def _symbol_secret(sp: Span, cand: str) -> bool:
    """키워드 자리 값을 판별기가 해시·ID로 볼 때, 값에 해시·ID에는 없는 기호(`! # $ % ^ & * @ ~`)가 있으면 비밀번호다 —
    hex·base64·UUID·다이제스트는 이 기호를 쓰지 않는다(`REDIS AUTH: "XBfhXINjys%U"` — v2 dev terminal_112, 2026-10-28)."""
    from pixelclean.detect.rules.structural import _codeish, _pw_shape
    v = cand.strip("\"'`")
    return (sp.rule_id in ("struct-assign", "struct-label", "struct-space", "struct-header")
            and bool(re.search(r"[!#$%^&*@~]", v)) and _pw_shape(v) and not _codeish(v) and not _markup_like(v)
            and not _PLACEHOLDERISH.search(v) and not re.search(r"[\[({<]", v))


def _secret_key_slot(key: re.Match | None, cand: str) -> bool:
    """값이 분명한 시크릿 키 이름(`client_secret`, `X-Api-Key`, `JWT_SECRET`) 바로 뒤에 적힌 토큰인가: 16자 이상, 토큰 글자뿐, 숫자 포함.
    `cache_key = <md5>`, `next_page_token: …`, `api_key_hash = …`는 키 이름에서 빠진다. 값이 식별자 모양이면(변수를 넘기는
    `entity_mask2_token=entity_mask2_token` — 시크릿 없는 코드 2만 조각에서 나온 오탐 2건) 값이 아니다."""
    from pixelclean.detect.rules.structural import secret_key_name
    v = cand.strip("\"'`")
    if re.fullmatch(r"[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+|[a-z]+(?:[A-Z][a-z0-9]+)+", v):
        return False
    return (key is not None and bool(key.group(1).split()) and secret_key_name(key.group(1).split()[-1])
            and re.fullmatch(r"[A-Za-z0-9+/=_\-]{16,}", v) is not None and bool(re.search(r"\d", v)))


def _bearer_slot(sp: Span, cand: str) -> bool:
    """`Authorization: Bearer 값` 자리의 토큰 모양 값(16자 이상, 토큰 글자뿐, 문자 종류 둘 이상)."""
    v = cand.strip("\"'`")
    return (sp.rule_id == "struct-header" and re.fullmatch(r"[A-Za-z0-9+/=_\-.~]{16,}", v) is not None
            and sum(bool(re.search(p, v)) for p in (r"[a-z]", r"[A-Z]", r"\d")) >= 2)


# 키 이름이 값이 해시·ID임을 밝힌다: commit_sha, image_digest, etag, checksum, request_id, deviceId …
_HASHY_KEY = re.compile(r"(?i)sha\d*|hash|digest|checksum|commit|etag|fingerprint|uuid|guid|integrity|nonce|(?:^|[_\-.])ids?$|[a-z]Ids?$")


def _keyed_slot(text: str, sp: Span) -> bool:
    """구조 생성기가 키 이름 자리(할당·라벨·헤더·플래그·URL 파라미터·표 머리글)에서 뽑은 값인가, 그리고 그 키가 해시·ID 이름이 아닌가.
    키는 같은 줄 값 앞의 마지막 단어, 값이 줄 맨 앞이면 윗줄의 마지막 단어(`client_secret=` ↵ 값)."""
    from pixelclean.detect.rules.structural import _NOT_SECRET_NAME, _codeish, _secretish, literal_password_slot
    v = text[sp.start:sp.end].strip("\"'`")
    ls = text.rfind("\n", 0, sp.start) + 1
    # 해시처럼 생긴(16자 이상, 숫자 있음) 적어 둔 값만 — 상수 참조 `{"X-Api-Key": API_KEY}`, 경로 `invoices/nov.pdf`, 코드 할당
    # `lp2bs_signature = lp2bp_signature`는 아니다. 적어 둔 값 판정은 D3와 같은 literal_password_slot, 값이 줄 맨 앞이면 윗줄이 `키=`·`키:`로 끝날 때
    if not (sp.rule_id or "").startswith(("struct-", "layout-")) or len(v) < 16 or not _secretish(v) or not re.search(r"\d", v):
        return False
    if any(_codeish(piece) for piece in re.split(r"[:\s]+", v) if piece):
        return False   # 줄바꿈 잇기가 붙인 `antlr4.BufferedTokenStream…` ↵ `:param` — 조각이 코드 식(점 경로·호출)이다
    prev = text[text.rfind("\n", 0, ls - 1) + 1:ls].rstrip() if ls > 0 else ""
    if not (literal_password_slot(text, sp.start, sp.end) or (not text[ls:sp.start].strip("\"'` ") and re.search(r"[A-Za-z]\w*\s*[:=]$", prev))):
        return False
    words = re.findall(r"[A-Za-z][\w.\-]*", text[max(ls, sp.start - 60):sp.start])
    if not words and ls > 0:
        words = re.findall(r"[A-Za-z][\w.\-]*", text[max(text.rfind("\n", 0, ls - 1) + 1, ls - 60):ls])
    # 페이지 토큰·커서·상태값 이름(`next_page_token`, `sync_token`)도 시크릿 키 이름이 아니다 — secret_key_name과 같은 목록 (병합 v3.13)
    return not (words and (_HASHY_KEY.search(words[-1]) or _NOT_SECRET_NAME.search(words[-1])))


def _exempt_slot(sp: Span, cand: str) -> bool:
    from pixelclean.detect.rules.structural import _pw_shape, _weak_slot_value
    rid = sp.rule_id or ""
    if rid.startswith("layout-") or rid in ("ctx-neighbor", "ctx-chat", "ctx-answer"):
        return True
    # v3.9: 비밀번호 전용 자리가 받은 약한 값(`비번 1234`, `-padmin`, `admin / 8882`)도 면제 — 모양으로는 판별기가 해시·예시로 내린다
    return rid in _PW_SLOTS and sp.type == "password" and (_pw_shape(cand) or _weak_slot_value(cand.strip("\"'`")))


def stage2_loaded() -> bool:
    """판별기(LightGBM 파일 또는 cross-encoder)가 실제로 쓰이는가. False면 같은 피처 위의 휴리스틱으로 돈다 — 서버는 이때 뜨지 않는다."""
    return bool(CROSS_MODEL) or DEFAULT_MODEL.exists()


@lru_cache(maxsize=2)
def _load_booster(path: Path):
    if not path.exists():
        return None
    import lightgbm as lgb
    return lgb.Booster(model_file=str(path))


@lru_cache(maxsize=4)
def model_version(model_path: Path | None = None) -> str:
    """응답·로그에 실을 버전: `rules-v3.4+stage2-v3-83f-<학습 시각>-<파일 해시 8자>`. 모델이 없으면 `rules-v3.4+rules-only`."""
    import hashlib
    import json
    from pixelclean.detect.rules import RULES_VERSION
    path = model_path or DEFAULT_MODEL
    if not path.exists():
        return f"{RULES_VERSION}+rules-only"
    digest = hashlib.md5(path.read_bytes()).hexdigest()[:8]
    meta = path.with_suffix(".json")
    if meta.exists():
        m = json.loads(meta.read_text(encoding="utf-8"))
        return f"{RULES_VERSION}+stage2-{m.get('features', 'v3')}-{m.get('n_features', '?')}f-{m.get('created', '')[:10]}-{digest}"
    booster = _load_booster(path)
    return f"{RULES_VERSION}+stage2-{booster.num_feature() if booster else '?'}f-{digest}"


@lru_cache(maxsize=1)
def _load_cross(path: str):
    """(score fn, 임계값). 임계값은 학습 때 MSR val에서 고른 값(msr_eval.json), 없으면 0.5."""
    import json
    from pixelclean.detect.filter.cross import load_cross
    meta = Path(path, "msr_eval.json")
    thr = json.loads(meta.read_text(encoding="utf-8"))["threshold"] if meta.exists() else 0.5
    return load_cross(path), float(thr)


def _heuristic_proba(f: dict[str, float]) -> tuple[float, float, float]:
    if f["placeholder_shape"] or f["value_equals_key"]:
        return 0.05, 0.9, 0.05
    if f["placeholder_word"] or (f["sequential"] and f["entropy"] < 3.0) or f["max_run"] >= 6:
        return 0.2, 0.7, 0.1
    if f["is_hash_or_id"] and f["dist_secret_kw"] > 40:
        return 0.15, 0.05, 0.8
    if f["dist_id_kw"] < f["dist_secret_kw"] and f["dist_id_kw"] < 24 and f["is_hex"]:
        return 0.2, 0.05, 0.75
    return 0.85, 0.05, 0.1


def classify(text: str, start: int, end: int, model_path: Path | None = None,
             rule_id: str | None = None) -> tuple[float, float, float]:
    """(P(genuine), P(placeholder), P(irrelevant)). 모델 파일의 피처 수로 v2(36)·v3 추출기를 고른다 — 옛 모델 파일도 그대로 돈다."""
    booster = _load_booster(model_path or DEFAULT_MODEL)
    if booster is None:
        return _heuristic_proba(dict(zip(FEATURE_NAMES, extract(text, start, end))))
    if booster.num_feature() == len(FEATURE_NAMES):
        feats = extract(text, start, end)
    else:
        from pixelclean.detect.filter.features_v3 import extract as extract_v3
        # v3.x 피처는 뒤에만 덧붙인다 → 옛 v3 모델(76피처)은 앞부분만 넘기면 그대로 돈다
        feats = extract_v3(text, start, end, rule_id)[:booster.num_feature()]
    p = booster.predict([feats])[0]
    return float(p[0]), float(p[1]), float(p[2])


def stage2(text: str, spans: list[Span], preset: str = "balanced", model_path: Path | None = None,
           genuine_threshold: float | None = None) -> list[Span]:
    """탈락 대신 보조 클래스로 재분류한다 — 검수 UI에서 사용자가 되살릴 수 있게. genuine_threshold는 스윕용 덮어쓰기."""
    thr = genuine_threshold if genuine_threshold is not None else threshold(preset, "stage2_genuine_threshold")
    cross = _load_cross(CROSS_MODEL) if CROSS_MODEL else None
    if cross is not None:
        # 일반 경로로 갈 후보를 한 배치로 채점해 둔다 (스팬마다 모델을 부르면 느리다)
        score, cross_thr = cross
        general = [sp for sp in spans if sp.type in SECRET_TYPES]
        cross_p = dict(zip((id(sp) for sp in general), score([(text, sp.start, sp.end) for sp in general])))
        if genuine_threshold is None:
            thr = cross_thr
    pems = pem_ranges(text)
    out = []
    for sp in spans:
        cand = text[sp.start:sp.end]
        if sp.type in SECRET_TYPES and (_HARD_PLACEHOLDER.search(cand) or _placeholder_conn(cand)):
            # `SENTRY_DSN: XXXXXXXX`, `sk_test_XXXXXXXXXXXXXXXX`, `<YOUR_TOKEN>` — 공급자 규칙이 잡아도 예시 값이다
            out.append(sp.model_copy(update={"type": "placeholder", "confidence": 0.95}))
            continue
        if sp.type not in SECRET_TYPES:
            if sp.type in ("phone", "email", "rrn", "card") and _PLACEHOLDER_PII.search(cand):
                sp = sp.model_copy(update={"type": "placeholder"})
            out.append(sp)
            continue
        # PEM은 룰이 헤더를 봤거나 근처에 "PRIVATE KEY" 헤더가 있을 때만 면제한다. 모델이 헤더 없이 찍은 private_key는
        # 홀드아웃 오탐의 최대 단일 출처(81/253)였다 — 아래 일반 경로로 보내 base64 덩어리인지 판별한다.
        # 개인 키는 BEGIN~END 블록 안에만 있다. 블록 밖의 private_key 예측은 모델이 base64 비슷한 긴 토큰이나 PEM 옆 줄
        # ("kind: Secret", "stringData:")을 본문으로 착각한 것 — 본학습 KoELECTRA 홀드아웃 오탐의 76%(986/1300)가 이거였다.
        # "헤더가 ±200자 안에 있나"로는 옆 줄이 통과해서(50건 잔존) 블록 범위와 실제로 겹치는지로 본다.
        pem_evidence = sp.rule_id == "pem-block" or any(min(sp.end, e) > max(sp.start, s) for s, e in pems)
        if sp.type == "private_key" and not pem_evidence:
            # LightGBM에 보내면 엔트로피가 높아 "진짜"로 통과하므로 여기서 바로 보조 클래스로 내린다(검수 UI에서 되살릴 수는 있다).
            out.append(sp.model_copy(update={"type": "hash_or_id", "confidence": round(min(sp.confidence, 0.5), 4)}))
            continue
        # conn-string(scheme://user:pass@host)은 형식 자체가 증거인데 신뢰도 0.9라 일반 경로로 가서 MSR 판별기가
        # hash_or_id로 뒤집었다(시연 이미지·홀드아웃 접속 문자열 0.75의 원인) → 공급자 규칙과 같은 면제 경로로
        if sp.type == "private_key" or sp.rule_id == "conn-string" or _exempt_slot(sp, cand) or (
                sp.rule_id and sp.rule_id not in ("generic-api-key", "entropy")
                and sp.source != "model" and sp.confidence >= 0.95):
            # 접두어가 고정된 공급자 규칙은 형식 자체가 증거 — placeholder 여부만 본다
            g, p, _ = classify(text, sp.start, sp.end, model_path, sp.rule_id)
            if p > 0.8 and ((sp.type == "password" and sp.rule_id != "ctx-chat")
                            or (sp.rule_id == "conn-string" and _CONN_USERINFO.search(cand))):
                # 룰북 v3.8.1 D3: 비밀번호 자리(자격증명 든 URL 포함)를 확률만 보고 예시값으로 내리지 않는다 — 가리되 확인 필요.
                # 규칙으로 확실한 예시값(템플릿·로컬 호스트의 단어)은 위 _placeholder_conn·_HARD_PLACEHOLDER가 먼저 거른다.
                # ctx-chat은 자리가 아니다: 키워드·라벨·질문 없이 대화 줄의 모양만으로 올린 후보라 판별기 판정을 따른다 (v3.8.2)
                out.append(sp.model_copy(update={"reason": "needs_review"}))
            else:
                out.append(sp.model_copy(update={"type": "placeholder"}) if p > 0.8 else sp)
            continue
        from pixelclean.detect.rules.structural import _PATH_VALUE, _codeish, literal_password_slot
        line_start = text.rfind("\n", 0, sp.start) + 1
        prefix = text[line_start:sp.start]
        if line_start and not prefix.strip("\"'` \t"):
            # 값이 줄 맨 앞이면 키는 윗줄 끝에 있다 — 말풍선이 `client_secret =` 뒤에서 줄을 바꾼다 (v3.11)
            prefix = text[text.rfind("\n", 0, line_start - 1) + 1:line_start - 1] + " " + prefix
        key = re.search(r"([A-Za-z_][\w .\-]{0,40}?)\s*[\"']?\s*(?::=|[:=])\s*[\"'`]*$", prefix)
        if key and re.search(r"(?i)example|sample|dummy|fake|mock", key.group(1)):
            # 키 이름이 예시임을 밝힌 값(`API_KEY_SAMPLE: …`, `example_key=…`) — 형식 규칙이 아닌 후보만 (v3.5)
            out.append(sp.model_copy(update={"type": "placeholder", "confidence": 0.9}))
            continue
        if key and sp.type == "password" and key.group(1).split()[-1].lower() == "pwd" and _PATH_VALUE.fullmatch(cand.strip("\"'`")):
            # 셸 변수 PWD(작업 폴더)의 경로 값 — 판별기가 통과시켜도 비밀번호가 아니다. 다른 키(`DB_PASSWORD=/x9Kq`)는 건드리지 않는다 (v3.8.2)
            out.append(sp.model_copy(update={"type": "hash_or_id", "confidence": 0.9}))
            continue
        if _codeish(cand.strip("\"'`")) and not re.match(r"[\"'`]?eyJ[A-Za-z0-9_\-]{17,}\.", cand):
            # `token[:-1]`, `n.lower()`, `OAuthFlowClientCredentials` — 코드 식·식별자 (시크릿 없는 코드 5만 조각 오탐, 2026-10-27)
            # 단, 줄바꿈에 잘린 JWT 머리(`eyJhbGci…VCJ9.eyJzd`)는 `이름9.속성` 꼴이라 코드 식으로 보였다 — `eyJ`로 시작하면 아니다 (v3.11)
            out.append(sp.model_copy(update={"type": "hash_or_id", "confidence": 0.9}))
            continue
        g, p, i = classify(text, sp.start, sp.end, model_path, sp.rule_id)
        if cross is not None:
            g = cross_p[id(sp)]  # 진위는 cross-encoder가, 보조 클래스 구분은 LightGBM이
        if g >= thr:
            out.append(sp.model_copy(update={"confidence": round(min(sp.confidence, max(g, 0.05)), 4)}))
        elif p >= i and _contaminated_placeholder(sp, cand):
            out.append(sp.model_copy(update={"confidence": round(max(g, 0.5), 4)}))
        elif i > p and _symbol_secret(sp, cand):
            out.append(sp.model_copy(update={"type": "password", "confidence": round(max(g, 0.5), 4)}))
        elif sp.type == "password" and literal_password_slot(text, sp.start, sp.end):
            # 룰북 v3.8.1 D3: 비밀번호 자리 값을 판별기가 확률만 보고 예시값·해시로 내렸다 → 비밀번호로 남겨 가리고 확인 필요로 표시.
            # 판별기 주 학습 데이터(MSR)와 자리 증거가 어긋나는 곳이고, 틀렸을 때 비용이 비대칭이다(CLI mask에는 검수가 없다).
            # 적어 둔 값(리터럴)일 때만 — 코드의 `password = username`·`kwargs[`는 판별기 판정을 따른다
            out.append(sp.model_copy(update={"confidence": round(max(g, 0.05), 4), "reason": "needs_review"}))
        elif (sp.type in ("api_key", "token") and ((i > p and (_secret_key_slot(key, cand) or _bearer_slot(sp, cand)))
                                                    or (_bearer_slot(sp, cand) and cand.lstrip("\"'`").startswith("eyJ")))
              or i > p and _keyed_slot(text, sp)):
            # 룰북 v3.8.1 2절 단서: 해시처럼 생겨도 시크릿 키 이름 바로 뒤에 있으면 가린다(`client_secret = 9f8e…`).
            # 판별기는 값의 모양만으로 hex 40자를 해시로 내린다 — 잡음 벤치마크에서 `client_secret = <hex 40>`의 46%(11/24).
            # `Authorization: Bearer 값`도 같은 자리다(룰북 토큰 행): OCR이 JWT의 점을 틀리면 형식 규칙이 빠지고 머리 조각만 남아 해시로 내려갔다.
            # D3와 같은 방식으로 가리되 확인 필요로 표시한다. 예시값으로 본 것(p ≥ i)은 건드리지 않는다 — 단, Bearer 자리의 `eyJ…`는
            # JWT의 머리 조각이다(base64로 쓴 `{"`). 모든 JWT가 같은 글자로 시작해 판별기가 예시값으로 보기도 한다 (v3.11)
            # _keyed_slot(rules-v3.9)은 같은 단서를 키 이름 목록이 아니라 자리로 본다: 구조 생성기가 키 이름 자리에서 뽑은, 적어 둔 값이고
            # 키 이름이 해시·ID임을 밝히지 않으면(`commit_sha`, `digest`, `*_id`) 가린다 — 목록에 없는 키 이름(레드팀 16진수 값)까지
            out.append(sp.model_copy(update={"confidence": round(max(g, 0.05), 4), "reason": "needs_review"}))
        elif p >= i:
            out.append(sp.model_copy(update={"type": "placeholder", "confidence": round(p, 4)}))
        else:
            out.append(sp.model_copy(update={"type": "hash_or_id", "confidence": round(i, 4)}))
    return out
