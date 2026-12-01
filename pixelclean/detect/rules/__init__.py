"""Stage 0: gitleaks 규칙 + 한국 식별자 (+ 선택적 엔트로피)."""
from __future__ import annotations

import re

from pixelclean.detect.rules.entropy import find_high_entropy
from pixelclean.detect.rules.gitleaks import find_gitleaks
from pixelclean.detect.rules.korean import find_korean_identifiers
from pixelclean.detect.rules.structural import find_structural_candidates
from pixelclean.schema import Span

# 후보 생성 규칙·줄바꿈 잇기·판별 보정의 버전. 응답·로그의 model_version 앞에 붙는다(판별기 가중치와 따로 바뀐다)
RULES_VERSION = "rules-v3.13.1"

# OCR은 "-----"를 "-"나 "—"로 줄여 읽고, 점으로도 읽는다(`.....BEGIN`, `KEY-..-` — 레드팀 R2). 'I'를 빠뜨리기도 한다(`PRVATE`) (rules-v3.9)
_DASH = r"[-–—_~.]+"
# OCR이 머리줄 뒤쪽 대시를 못 읽으면(`-----BEGIN PRIVATE KEY`) 블록이 열리지 않아 본문이 줄마다 엔트로피 후보로만 가려지고
# 짧은 꼬리가 샜다 → `KEY`가 줄 끝이면 뒤 대시 없이도 머리줄이다. 앞 표식은 둘 이상(마크다운 목록 `- BEGIN PRIVATE KEY`는 아니다) (v3.10)
_PEM_BEGIN = re.compile(rf"{_DASH}\s*BEG[I1l]N[ A-Z0-9]*PR[I1l]?VATE\s*KEY(?:\s*BLOCK)?\s*{_DASH}"
                        rf"|[-–—_~.]{{2,}}\s*BEG[I1l]N[ A-Z0-9]*PR[I1l]?VATE\s*KEY(?:\s*BLOCK)?[ \t]*(?=\n|\Z)")
_PEM_END = re.compile(rf"{_DASH}\s*END[ A-Z0-9]*PR[I1l]?VATE\s*KEY(?:\s*BLOCK)?(?:\s*{_DASH})?")
_PEM = re.compile(rf"(?:{_PEM_BEGIN.pattern}).*?(?:{_PEM_END.pattern}|\Z)", re.S)
# 스킴·구분자에 OCR 혼동을 허용한다: o↔0, l↔1↔I, s↔5, ://가 ;// 또는 :/ 로 읽히는 경우. 홀드아웃 미탐 13~15건이 전부
# "노이즈 3%가 scheme://를 깨서 정규식 실패"였다(ablation의 connection_string/other). 사용자명·비밀번호·호스트 구조는 그대로 요구한다.
# 2026-10-27 이미지 변형(축소·재압축) 강건성 분석에서 추가: `\b` 대신 ASCII 경계(한글 바로 뒤 `쪽은amqp:/`에서 \b가 실패),
# `mysq://`(l 탈락), 비밀번호 안 OCR 공백(`hello_517 !! @cache`: 기호로 시작하는 짧은 조각만), `@` 앞뒤 공백.
_CONN_SCHEME = (
    r"(?<![A-Za-z0-9])(?:p[o0]stgres(?:q[l1I]?)?|p[o0]stgre|mysq[l1I]?|mariadb|m[o0]ng[o0]db(?:\+ ?s ?rv)?|redis{1,2}|redi[s5]{1,2}|"
    r"am[qg]p[s5]?|m[s5]{2}q[l1I]|[s5]q[l1I]server|jdbc:[a-z0-9]+)"
    # SQLAlchemy식 드라이버 접미사 `postgresql+psycopg2://`, `mysql+pymysql://` (v3.9 — 개발용 화면 6/6 미탐)
    r"(?:\+ ?[a-z][a-z0-9]{1,11})?")
_CONN = re.compile(
    _CONN_SCHEME +
    # 사용자명 뒤 OCR 공백(`skinnerpeter :Master…`), 비밀번호 속 공백 뒤 숫자 조각(`Korea 462!l@…`)도 허용 (2026-10-28)
    # 비밀번호 속 '@'(`seoul@229*@prod-db…`): 비밀번호 칸은 '@'까지 먹고 되돌아가 마지막 '@'에서 호스트를 시작한다
    # 사용자명은 비어도 된다: `redis://:비밀번호@cache:6379` (룰북 v3.8.1 D1)
    r"[:;]/{1,2}[^\s:;/@\"']*\s?[:;][^\s\"']+(?: [^\sA-Za-z@\"'][^\s\"']{0,8})*\s?@\s?[^\s\"'<>@]+"
    # OCR이 호스트의 '.' 뒤에 공백을 넣는다(`@db. internal:5432/app`, 실화면 dev 2건) — 점 뒤 공백 + 호스트 조각만 잇는다
    r"(?:(?<=\.)\s(?=[a-z][a-z0-9-]*[.:/])[^\s\"'<>]+)?", re.I)

# OCR이 구분자 옆에 공백을 넣은 접속 문자열 (v3.10): `postgres: //svc : 비밀번호@ledger-pg. corp: 5432/svc`. 값의 글자는 다 맞게
# 읽혔는데 _CONN이 처음부터 맞지 않아 비밀번호 조각만 엔트로피 후보가 됐다 — 레드팀 실사용 미탐의 최대 유형(48건 중 12건, 큰 글씨 터미널).
# _CONN이 이미 받는 공백(사용자명 쌍점 앞, `@` 앞뒤, 호스트 점 뒤)에 더해 넷을 받는다:
#   스킴 쌍점 뒤(`postgres: //`) · 사용자명 쌍점 뒤(`svc: 비밀번호` — 뒤 조각이 6자 이상일 때만)
#   호스트 점 앞(`ledger-pg . corp`) · 포트 쌍점 앞뒤(`corp : 5432`, `corp: 5432` — 뒤가 포트 숫자일 때만)
# 그리고 비밀번호 안 공백 하나: 뒤 조각이 곧바로 `@`로 이어질 때만(`svc:Hq 7ZtLm…Ga8@host`).
# 화면 전체에서 "좁은 공백을 지우는" 방식은 쓰지 않는다 — 보통 공백의 17~32%도 글리프 간격이 좁다. 스킴이 보이는 자리의 구분자 옆만 본다
_CONN_SPACED = re.compile(
    _CONN_SCHEME +
    r" ?[:;] ?/{1,2}[^\s:;/@\"']*(?: ?[:;]| ?[:;] (?=[^\s\"']{6}))"
    r"[^\s\"']+(?: [^\sA-Za-z@\"'][^\s\"']{0,8})*(?: [^\s\"'@]{1,40}(?=\s?@))?\s?@\s?[^\s\"'<>@]+"
    r"(?:(?<=\.) (?=[a-z][a-z0-9-]*[.:/])[^\s\"'<>]+"
    r"| \. ?(?=[a-z][a-z0-9-]* ?[.:/])[^\s\"'<>]+"
    r"|(?: ?: |(?<=:) | :)(?=\d{2,5}(?:[/?]|(?![A-Za-z0-9])))[^\s\"'<>]+)*", re.I)

# 룰북 v3.8.1 D1: DB 밖 스킴(https·ftp·smb·ssh·git·ldap …)도 `user:비밀번호@host`가 들어 있으면 URL 전체를 접속 문자열로 본다.
# 비밀번호 칸에 '/'를 허용하지 않는다 — `http://localhost:3000/users/@alice` 같은 경로 속 '@'를 자격증명으로 읽지 않게.
# 사용자명은 비어도 된다(`redis://:pw@cache`는 DB 스킴이라 위 _CONN, 여기서는 `https://:pw@host`)
_CONN_URL = re.compile(
    r"(?<![A-Za-z0-9])(?:https?|s?ftps?|smb|cifs|ssh|svn|git|wss?|ldaps?|rsync|davs?)://"
    # 둘째 꼴: OCR이 `@` 옆에 공백을 넣었다(`https://deploy:값 @git`). 포트(`https://host:8080 @alice`)가 아니게 6자 이상·숫자뿐 아님 (v3.11)
    r"[\w.\-%]{0,40}:(?:[^\s/\"'<>]+@|(?!\d+ ?@)[^\s/\"'<>]{6,} ?@ ?)[A-Za-z0-9\[][^\s\"'<>@]*", re.I)


# 공급자 접두어 키에서 OCR이 구분자 `_`·`-`를 공백·점·엔대시로 읽은 경우(`sk_live Payj…`, `ghp.Ime5…`, `xoxb 6820…`).
# gitleaks 정규식은 정확한 구분자를 요구해서 전부 놓친다(실화면 dev 축소·재압축 변형에서 발견, 2026-10-27).
# 접두어 + 본문 길이 조건은 그대로 요구한다 — 구분자만 관대하게 본다.
_SEP = r"[_.\- ]{1,2}\s?"   # 구분자 1~2글자(OCR이 `--`로 두 번 읽음) + 공백·줄바꿈 하나(말풍선에서 꼬리가 다음 줄로)
_PROVIDER_OCR = [
    (re.compile(rf"(?<![A-Za-z0-9])(?:sk|rk|pk){_SEP}(?:live|test){_SEP}(?:[A-Za-z0-9]\n?){{16,99}}(?<!\n)"), "api_key"),
    (re.compile(rf"(?<![A-Za-z0-9])gh[pousr]{_SEP}[A-Za-z0-9]{{30,40}}(?![A-Za-z0-9])"), "token"),
    (re.compile(rf"(?<![A-Za-z0-9])github{_SEP}pat{_SEP}[A-Za-z0-9_]{{20,90}}"), "token"),
    (re.compile(rf"(?<![A-Za-z0-9])glpat{_SEP}[A-Za-z0-9_\-]{{20}}"), "token"),
    (re.compile(rf"(?<![A-Za-z0-9])xox[abposr]{_SEP}\d{{8,13}}{_SEP}\d{{8,13}}{_SEP}[A-Za-z0-9]{{16,32}}"), "token"),
    (re.compile(rf"(?<![A-Za-z0-9])npm{_SEP}[A-Za-z0-9]{{36}}"), "api_key"),
    (re.compile(rf"(?<![A-Za-z0-9])sk{_SEP}(?:proj|ant|svcacct){_SEP}[A-Za-z0-9_\-]{{20,}}"), "api_key"),
    # SendGrid `SG.<22>.<43>` — OCR이 점 뒤에 공백을 넣는다(v2 dev terminal_135). 두 조각 길이는 그대로 요구
    (re.compile(r"(?<![A-Za-z0-9])SG\. ?[A-Za-z0-9_\-]{20,24}\. ?[A-Za-z0-9_\-]{40,46}(?![A-Za-z0-9_\-])"), "api_key"),
]
# 길이가 고정된 키 안에 OCR 공백이 하나 끼면(`AIzaADhbr _5ysmP2…`) 정규식이 둘로 쪼갠다 — 공백을 뺀 본문 길이가 정확할 때만 (v3.5)
_SPLIT_FIXED = [(re.compile(r"(?<![A-Za-z0-9])AIza([\w\-]{1,34}) ([\w\-]{1,34})(?![\w\-])"), 35, "api_key"),
                (re.compile(r"(?<![A-Za-z0-9])gh[pousr]_([A-Za-z0-9]{1,35}) ([A-Za-z0-9]{1,35})(?![A-Za-z0-9])"), 36, "token")]


def find_provider_ocr(text: str, block: int = 0) -> list[Span]:
    from pixelclean.detect.rules.wrap import wrap_trim
    spans = []
    for rx, typ in _PROVIDER_OCR:
        for m in rx.finditer(text):
            e = wrap_trim(text, m.start(), m.end()) if "\n" in m.group() else m.end()   # 다음 줄 단어·줄 번호는 꼬리가 아니다
            spans.append(Span(block=block, start=m.start(), end=e, type=typ, confidence=0.95, source="rule",
                              rule_id="provider-ocr"))
    for rx, n, typ in _SPLIT_FIXED:
        for m in rx.finditer(text):
            if len(m.group(1)) + len(m.group(2)) == n:
                spans.append(Span(block=block, start=m.start(), end=m.end(), type=typ, confidence=0.95, source="rule",
                                  rule_id="provider-ocr"))
    return spans


def pem_ranges(text: str) -> list[tuple[int, int]]:
    """BEGIN ~ END(없으면 끝까지) 구간. Stage 2가 private_key 예측을 '블록 안'인지로 검증할 때 쓴다."""
    return [(m.start(), m.end()) for m in _PEM.finditer(text)]


_B64_RUN = re.compile(r"[A-Za-z0-9+/=]{16,}")


def _pem_body(text: str, m: re.Match) -> tuple[int, int]:
    """PEM 매치에서 BEGIN·END 머리줄을 뺀 본문 구간. 머리줄에는 비밀이 없고, 실화면 정답 박스도 본문 줄만 덮는다
    (머리줄 박스가 오탐 박스로 세어졌다 — dev ide_032·033).
    머리줄은 줄 단위로 뺀다: OCR이 대시를 점으로 읽으면(`KEY-..-`, `.--END`) 정규식이 점 앞에서 끝나 남은 조각이 본문으로
    들어갔다(레드팀 R2 오탐 15, rules-v3.9). 같은 줄에 본문이 이어지는 한 줄 PEM(JSON의 `\\n`)은 그대로 둔다."""
    s = _PEM_BEGIN.match(text, m.start()).end()
    nl = text.find("\n", s, m.end())
    if nl != -1 and not _B64_RUN.search(text, s, nl):
        s = nl
    while s < m.end() and text[s] in " \t\n":
        s += 1
    # 머리줄 앞에 줄 번호가 있으면(`4 -----BEGIN …`) IDE 화면이다 — 첫 본문 줄 앞의 번호는 가리지 않는다 (병합 v3.13)
    lead = re.match(r"\d{1,4}[ \t]+(?=\S)", text[s:m.end()])
    if lead and re.search(r"(?:^|\n)[ \t]*\d{1,4}[ \t]+$", text[:m.start()]):
        s += lead.end()
    end = _PEM_END.search(text, s, m.end())
    e = end.start() if end else m.end()
    if end:
        ls = text.rfind("\n", s, e) + 1 or s
        if not _B64_RUN.search(text, ls, e):
            e = ls
    while e > s and text[e - 1] in " \t\n":
        e -= 1
    nl = text.rfind("\n", s, e)
    if nl != -1 and re.fullmatch(r"\s*\d{1,4}\s*", text[nl + 1:e]):   # END 줄 앞의 IDE 줄 번호 `5 `
        e = nl
    return s, e


# '@'를 OCR이 전부 'a'로 읽은 접속 문자열(`redis://sara83:summera1262#aprod-db.cluster.local:6379/app`): '@'가 없어 _CONN이
# 실패한다. 사용자명:… 뒤에 점 있는 호스트와 포트가 이어지는 구조를 요구한다(`redis://host:6379`, `postgres://db.internal:5432`는 안 걸린다).
_CONN_NO_AT = re.compile(
    r"(?<![A-Za-z0-9])(?:p[o0]stgres(?:q[l1I]?)?|mysq[l1I]?|mariadb|m[o0]ng[o0]db(?:\+ ?s ?rv)?|redis{1,2}|amqp[s5]?|mssql)"
    r"(?:\+ ?[a-z][a-z0-9]{1,11})?[:;]/{1,2}[^\s:;/@\"']+[:;][^\s/@\"':]{3,}?(?: [^\s/@\"':]{1,10}?){0,2}"   # OCR 공백 2개까지(`gksrmf_929 !! Q10.0.3.17`)
    r"\.(?:[A-Za-z][\w.\-]*|\d{1,3}(?:\.\d{1,3}){1,2}):\d{2,5}(?:/[\w.\-]*)?", re.I)   # IP 호스트·비밀번호 속 OCR 공백 1개
# 같은 경우인데 호스트에 점이 없다(compose 서비스명 `postgres://postgres:postgres0db:5432/app`, 룰북 D2 — 렌더 확인 2026-11-06).
# `사용자:X:포트`는 '@'가 없으면 URL 문법에 없는 꼴이라 X가 비밀번호+호스트다. X는 글자로 끝나야 한다(`h1:27017,h2:27017`은 숫자)
_CONN_NO_AT_BARE = re.compile(
    r"(?<![A-Za-z0-9])(?:p[o0]stgres(?:q[l1I]?)?|mysq[l1I]?|mariadb|m[o0]ng[o0]db(?:\+ ?s ?rv)?|redis{1,2}|amqp[s5]?|mssql)"
    r"(?:\+ ?[a-z][a-z0-9]{1,11})?[:;]/{1,2}[^\s:;/@\"']+[:;][^\s/@\"':,]{3,}(?<=[A-Za-z]):\d{2,5}(?:/[\w.\-]*)?", re.I)
# OCR이 스킴 뒤 `//`를 통째로 빠뜨렸다(`postgres:svc:비밀번호@ledger-pg.corp:5432/svc`, 어두운 채팅 화면). 슬래시가 없으면 스킴이라는
# 증거가 약하므로 `사용자:비밀번호@호스트:포트`가 전부 있을 때만 (v3.10)
_CONN_NO_SLASH = re.compile(
    r"(?<![A-Za-z0-9])(?:p[o0]stgres(?:q[l1I]?)?|mysq[l1I]?|mariadb|m[o0]ng[o0]db(?:\+ ?s ?rv)?|redis{1,2}|amqp[s5]?|mssql)"
    r"(?:\+ ?[a-z][a-z0-9]{1,11})?[:;](?!/)[A-Za-z0-9_.\-]{1,32}[:;][^\s/@\"':]{6,}@[A-Za-z0-9][\w.\-]*:\d{2,5}(?:/[\w.\-]*)?", re.I)


def conn_search(text: str) -> re.Match | None:
    """줄바꿈 잇기(pipeline)가 이어 붙인 줄을 다시 볼 때 쓰는 접속 문자열 검사 — 기본 꼴이 먼저, 없으면 OCR 공백 관용 꼴,
    그다음 DB 밖 스킴의 자격증명 URL(`https://deploy:값@` ↵ `git.acme.io/…` — D1은 모든 스킴이다, v3.11)."""
    return _CONN.search(text) or _CONN_SPACED.search(text) or _CONN_URL.search(text)


# PIN (rules-v3.9): Flask·Werkzeug 디버거 `Debugger PIN: 123-456-789`(노출되면 브라우저 콘솔에서 서버 코드 실행), HSM·스마트카드
# `--pin 1234`·`--so-pin`·`pin-value=1234`, 배포 승인 `pin - 381946`. 'pin' 바로 뒤 숫자 4~8자리(또는 3~4자리 묶음 2~4개)만 —
# GPIO 핀 번호(`LED_PIN = 13`, 1~2자리)·버전 고정(`pin the version`)·`pinMode(7, …)`은 아니다. 키워드 + 숫자 형식 자체가 증거
_PIN = re.compile(r"(?i)(?<![A-Za-z])(?:so[-_]?)?pin(?:[-_ ]?(?:code|value|number))?(?:[ \t]*[:=][ \t]*|[ \t]*-(?!-)[ \t]*|[ \t]+)"
                  r"[\"']?(\d{4,8}|\d{3,4}(?:-\d{3,4}){1,3})(?![\w.\-])")


def find_structural(text: str, block: int = 0) -> list[Span]:
    """gitleaks가 부분만 잡는 다중 라인 PEM과 자격증명 포함 접속 문자열을 통째로 잡는다."""
    spans = []
    for m in _PEM.finditer(text):
        s, e = _pem_body(text, m)
        if e > s:
            spans.append(Span(block=block, start=s, end=e, type="private_key", confidence=0.97, source="rule",
                              rule_id="pem-block"))
    conn = [m.span() for m in _CONN.finditer(text)]
    for m in _CONN_SPACED.finditer(text):
        # 공백 관용 꼴은 기본 꼴이 못 잡았거나 중간에서 끊긴 것을 넓힐 때만 쓴다(`…@ledger-pg` → `…@ledger-pg . corp : 5432/svc`)
        # 포트·경로까지 끝난 것은 넓히지 않는다 — 뒤의 ` : 30 replicas`는 문장이다
        over = [c for c in conn if min(m.end(), c[1]) > max(m.start(), c[0])]
        if m.span() not in conn and all(m.start() <= a and b <= m.end() and not re.search(r":\d{2,5}(?:/\S*)?$", text[a:b])
                                        for a, b in over):
            conn = [c for c in conn if c not in over] + [m.span()]
    spans += [Span(block=block, start=a, end=b, type="connection_string", confidence=0.9, source="rule", rule_id="conn-string")
              for a, b in sorted(conn)]
    for rx in (_CONN_NO_AT, _CONN_NO_AT_BARE, _CONN_NO_SLASH, _CONN_URL):
        spans += [Span(block=block, start=m.start(), end=m.end(), type="connection_string", confidence=0.9, source="rule",
                       rule_id="conn-string") for m in rx.finditer(text)
                  if not any(min(m.end(), q.end) > max(m.start(), q.start) for q in spans)]
    spans += [Span(block=block, start=m.start(1), end=m.end(1), type="password", confidence=0.95, source="rule", rule_id="pin")
              for m in _PIN.finditer(text)]
    return spans


# 룰북 v3.8.1 D4: 문서 공유 링크(Google Docs·Sheets·Slides·Forms, Drive 파일·폴더). 스킴부터 공백·따옴표까지
_SHARE_LINK = re.compile(
    r"(?:https?://)?(?:docs\.google\.com/(?:document|spreadsheets|presentation|forms)/d/(?:e/)?[\w\-]{10,}"
    r"|drive\.google\.com/(?:file/d/[\w\-]{10,}|drive/(?:u/\d+/)?folders/[\w\-]{10,}|open\?id=[\w\-]{10,}))"
    r"[^\s\"'<>]*")


def find_share_links(text: str) -> list[tuple[int, int]]:
    return [(m.start(), m.end()) for m in _SHARE_LINK.finditer(text)]


def find_pem_across_blocks(texts: list[str]) -> list[Span]:
    """OCR이 PEM 헤더·본문·푸터를 서로 다른 블록으로 쪼갠 경우: BEGIN이 열린 뒤 END까지의 블록을 통째로 잡는다."""
    spans: list[Span] = []
    opened_at: int | None = None
    idle = 0   # BEGIN 뒤로 본문 줄이 하나도 없던 블록 수
    numbered = False
    after_body = False   # 직전 줄이 본문 줄이었나 — 블록 경계를 넘어 이어진다(꼬리 줄이 다음 블록 첫 줄일 때)
    for i, text in enumerate(texts):
        if opened_at is None:
            m = _PEM_BEGIN.search(text)
            if m and not _PEM_END.search(text, m.end()):
                opened_at, idle = i, 0
                # 머리줄 앞에 줄 번호가 있으면(`4 -----BEGIN …`) IDE 화면이다 — 본문 줄 앞의 번호는 가리지 않는다
                numbered = re.search(r"(?:^|\n)[ \t]*\d{1,4}[ \t]+$", text[:m.start()]) is not None
                after_body = _pem_body_line(text.rstrip().rsplit("\n", 1)[-1])
            continue  # BEGIN이 있는 블록 자체는 find_structural이 \Z까지 잡는다
        end = _PEM_END.search(text)
        stop = end.start() if end else len(text)
        # 본문처럼 생긴 줄만 가린다. 읽기 순서로 BEGIN과 END 사이에 끼어든 사이드바(파일 이름)·줄 번호 칸을 통째로
        # 가리던 문제(실화면 dev ide_033: `server.key`·`.gitignore`·`Dockerfile`·`1`이 개인 키로 가려짐)
        # 본문 줄 바로 뒤의 짧은 base64 조각 줄은 줄바꿈된 꼬리다(말풍선에서 접힌 두세 글자 줄 — 레드팀 R2 미탐, rules-v3.9)
        # END 줄 앞 조각(`12 ----END`의 `12`)과 IDE 줄 번호(숫자만)는 꼬리가 아니다
        pos = 0
        rows = text[:stop].split("\n")
        body = [_pem_body_line(line) for line in rows]
        for k, line in enumerate(rows):
            # 줄바꿈으로 남은 짧은 꼬리(`==`, `x+tgjQwJ`, 말풍선에서 접힌 두세 글자 줄): 16자 미만이라 본문 줄 조건을 못 넘어 그 줄만 보였다.
            # 패딩(`=`)으로 끝나거나, 본문 줄 사이에 끼어 있거나(v3.9 개발용 화면), 바로 앞 줄이 본문일 때(블록 경계를 넘어서도 — 레드팀 R2,
            # rules-v3.9). 숫자뿐인 조각은 줄 번호다(END 줄 앞에 혼자 읽힌 `27`, v3.10). END와 같은 줄의 앞 조각은 본문 사이일 때만
            t = line.strip()
            last = k == len(rows) - 1
            prev_body = body[k - 1] if k > 0 else after_body
            tail = (not body[k] and 1 <= len(t) < 16 and re.fullmatch(r"[A-Za-z0-9+/]*={0,2}", t) is not None
                    and not re.fullmatch(r"\d{1,4}", t)
                    and (len(t) >= 2 and t.endswith("=")
                         or len(t) >= 2 and k > 0 and body[k - 1] and (last or body[k + 1])
                         or prev_body and not (end and last)))
            if body[k] or tail:
                lead = re.match(r"[ \t]*\d{1,4}[ \t]+(?=\S)", line) if numbered and body[k] else None
                a = pos + (lead.end() if lead else len(line) - len(line.lstrip()))
                spans.append(Span(block=i, start=a, end=pos + len(line.rstrip()), type="private_key", confidence=0.9,
                                  source="rule", rule_id="pem-block"))
            after_body = body[k]
            pos += len(line) + 1
        # 푸터를 못 찾아도 무한정 번지지 않게: 본문 없는 블록(사이드바·줄 번호 칸)이 8개 이어지면 닫는다. 본문·꼬리 블록은 세지 않는다 —
        # IDE·채팅은 접힌 줄마다 블록이 따로라 블록 수로만 세면 END 전에 끊겼다(v3.10, 레드팀 R2 data_47). 2048비트 키(본문 26줄)를
        # 줄마다 접어도 들어가게 전체는 64블록까지 (rules-v3.9)
        idle = 0 if any(body) else idle + 1
        if end or idle >= 8 or i - opened_at >= 64:
            opened_at = None
    return spans


def _pem_body_line(line: str) -> bool:
    """base64 본문 줄: 공백 3개 이하(OCR 삽입), base64 문자 비율 0.9 이상, 16자 이상, 문자 종류 2개 이상."""
    t = line.strip()
    compact = t.replace(" ", "")
    if len(compact) < 16 or t.count(" ") > 3:
        return False
    if sum(c.isalnum() or c in "+/=" for c in compact) / len(compact) < 0.9:
        return False
    return sum(bool(f(compact)) for f in (lambda x: any(c.islower() for c in x), lambda x: any(c.isupper() for c in x),
                                          lambda x: any(c.isdigit() for c in x))) >= 2


def stage0(text: str, block: int = 0, use_entropy: bool = False, use_struct: bool = False) -> list[Span]:
    """use_struct: 구조 기반 후보 생성기(강화판). 충실판 베이스라인 행에는 섞지 않는다."""
    structural = find_structural(text, block)
    pem = [sp for sp in structural if sp.rule_id == "pem-block"]
    # gitleaks private-key 규칙은 머리줄까지 잡는다 — PEM 규칙(본문만)이 같은 키를 잡았으면 버린다. 안 그러면 병합 뒤 머리줄·꼬리줄
    # 조각이 따로 살아남아 가려진다(합성 ablation 개인 키 오탐 72 = PEM 36개 × 2, 2026-10-27)
    gl = [sp for sp in find_gitleaks(text, block)
          if not (sp.type == "private_key" and any(min(sp.end, q.end) > max(sp.start, q.start) for q in pem))]
    spans = gl + structural + find_provider_ocr(text, block) + find_korean_identifiers(text, block)
    if use_entropy:
        spans += find_high_entropy(text, block)
    if use_struct:
        spans += find_structural_candidates(text, block)
    return spans
