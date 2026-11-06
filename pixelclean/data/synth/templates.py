"""합성 생성기 v1: 화면 종류별 텍스트 템플릿 → (라인별 세그먼트, 문자 스팬). v2의 HTML 렌더도 이 Sample을 입력으로 쓴다."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from pixelclean.data.synth.fakes import Fakes

# 필드 이름 → (15클래스 타입, Fakes 메서드 이름)
FIELDS = {
    "aws_key": ("api_key", "aws_access_key"), "aws_secret": ("api_key", "aws_secret_key"),
    "stripe": ("api_key", "stripe_key"), "google_key": ("api_key", "google_api_key"),
    "hex_key": ("api_key", "generic_hex_key"),
    "github_pat": ("token", "github_pat"), "slack": ("token", "slack_token"), "jwt": ("token", "jwt"),
    "bearer": ("token", "bearer_token"),
    "password": ("password", "password"), "conn": ("connection_string", "connection_string"),
    "name": ("name", "name"), "address": ("address", "address"), "phone": ("phone", "phone"),
    "email": ("email", "email"), "rrn": ("rrn", "rrn"), "card": ("card", "card"),
    "account": ("account", "account"), "emp": ("employee_id", "employee_id"),
    "placeholder": ("placeholder", "placeholder"), "hash": ("hash_or_id", "hash_or_id"),
    # 값 모양을 섞는 슬롯 — 한국어 문장 틀(korean.py)용
    "pw": ("password", "password_any"), "key": ("api_key", "api_key_any"), "tok": ("token", "token_any"),
    # 라벨 없는 채움 값
    "bank": (None, "bank"),
}

# 화면 종류 → 템플릿(라인 리스트) 목록. {필드}가 생성 값으로 치환된다. 무형식 비밀번호와 한국어 문맥 비중을 높게 둔다.
TEMPLATES: dict[str, list[list[str]]] = {
    "terminal": [
        ["$ export AWS_ACCESS_KEY_ID={aws_key}", "$ export AWS_SECRET_ACCESS_KEY={aws_secret}", "$ aws s3 ls"],
        ["$ git log --oneline -3", "{hash} fix login redirect", "{hash} bump deps",
         "$ git remote set-url origin https://{github_pat}@github.com/acme/app.git"],
        ["$ curl -H \"Authorization: Bearer {bearer}\" https://api.internal/v1/users",
         "{{\"id\": \"{hash}\", \"email\": \"{email}\"}}"],
        ["$ mysql -u root -p{password} -h 10.0.3.17", "Welcome to the MySQL monitor.", "mysql> select * from users;"],
        ["$ cat .env", "DB_PASS={password}", "DATABASE_URL={conn}", "SESSION_ID={hash}", "API_KEY={placeholder}"],
        ["[2026-03-02 10:21:07] INFO  login ok user={email} trace={hash}",
         "[2026-03-02 10:21:09] WARN  retry with token={jwt}"],
        ["$ ssh-keygen -y -f id_rsa", "{pem}"],
        ["$ psql \"{conn}\" -c '\\dt'", "         List of relations", " public | users | table | app"],
    ],
    "ide": [
        ["# settings.py", "SECRET_KEY = \"{hex_key}\"", "DEBUG = True",
         "DATABASES = {{\"default\": \"{conn}\"}}", "ADMIN_EMAIL = \"{email}\""],
        ["# config.yaml", "stripe:", "  secret_key: {stripe}", "  webhook_id: {hash}", "slack:",
         "  bot_token: {slack}", "  channel: \"#alerts\""],
        ["const client = new Client({{", "  apiKey: \"{placeholder}\",  // TODO: 환경변수로 이동",
         "  password: \"{password}\",", "  commit: \"{hash}\",", "}});"],
        ["// 테스트 계정", "const user = {{ name: \"{name}\", phone: \"{phone}\", pw: \"{password}\" }};"],
        ["GOOGLE_MAPS_KEY={google_key}", "GITHUB_TOKEN={github_pat}", "REQUEST_ID={hash}", "DB_PASSWORD={placeholder}"],
        ["# k8s/secret.yaml", "kind: Secret", "stringData:", "  tls.key: |", "{pem}"],
    ],
    "browser": [
        ["회원 상세 정보", "이름  {name}", "주민등록번호  {rrn}", "연락처  {phone}", "이메일  {email}",
         "주소  {address}", "사번  {emp}"],
        ["결제 수단 관리", "카드번호  {card}", "예금주  {name}", "환불 계좌  {bank} {account}"],
        ["API 설정", "Client ID  {hash}", "Client Secret  {hex_key}", "Callback URL  https://app.example.com/cb",
         "Access Token  {jwt}"],
        ["주문 #20260302-{hash}", "받는 분  {name}", "배송지  {address}", "휴대폰  {phone}"],
    ],
    "chat": [
        ["{name}", "서버 비번 {password} 이야 바꾸지 말고 써", "ㅇㅋ 고마워"],
        ["{name}", "회식비 {bank} {account} 로 보내주세요", "예금주 {name} 입니다"],
        ["관리자 계정 admin / {password} 로 들어가 보세요", "안 되면 {phone} 으로 전화 주세요"],
        ["신규 입사자 {name} ({emp}) 메일 {email} 생성 부탁드립니다", "임시 비밀번호는 {password} 입니다"],
        ["토큰 만료돼서 새로 발급했어요", "{slack}", "배포 커밋은 {hash} 입니다"],
        ["등본 떼려는데 주민번호 {rrn} 맞지?", "응 주소는 {address}"],
    ],
}

# 학습에 쓰지 않는 템플릿 "kind/index" — 처음 보는 문맥·레이아웃 평가용. 종류마다 하나 이상, MVP 5종을 모두 덮는다
# (terminal/7=접속 문자열, ide/5=개인 키는 평가 전용으로 추가한 템플릿).
# 값 생성기(fakes)는 공유하므로 "처음 보는 형식"이 아니라 "처음 보는 문맥"을 잰다.
HOLDOUT = frozenset({"terminal/3", "terminal/5", "terminal/7", "ide/2", "ide/5", "browser/2", "chat/2", "chat/4"})
SPLITS = ("all", "train", "holdout")
KO_HOLDOUT_PREFIX = "ko/holdout/"  # korean.py 평가용 문장 틀의 템플릿 id 접두어

_FIELD = re.compile(r"\{\{|\}\}|\{(\w+)\}")


def template_ids(kind: str, split: str = "all") -> list[int]:
    if split not in SPLITS:
        raise ValueError(f"split은 {SPLITS} 중 하나: {split!r}")
    ids = range(len(TEMPLATES[kind]))
    if split == "all":
        return list(ids)
    return [i for i in ids if (f"{kind}/{i}" in HOLDOUT) == (split == "holdout")]


def assert_no_holdout(templates: list[str]) -> None:
    """학습 경로에서 호출 — 평가용 템플릿이 섞이면 에러를 낸다."""
    leaked = HOLDOUT.intersection(templates) | {t for t in templates if t.startswith(KO_HOLDOUT_PREFIX)}
    if leaked:
        raise PermissionError(f"평가용 템플릿 {sorted(leaked)}는 학습에 쓸 수 없다 (build --split train으로 다시 만들 것)")


@dataclass
class Sample:
    kind: str
    lines: list[list[tuple[str, str | None]]]  # 라인 → [(텍스트, 타입|None)]
    text: str = ""
    spans: list[tuple[int, int, str]] = field(default_factory=list)  # (start, end, type), text 기준
    templates: list[str] = field(default_factory=list)  # 사용한 템플릿 "kind/index"


def _render_line(template: str, f: Fakes) -> list[tuple[str, str | None]]:
    segs: list[tuple[str, str | None]] = []
    pos = 0
    for m in _FIELD.finditer(template):
        if m.start() > pos:
            segs.append((template[pos:m.start()], None))
        if m.group() in ("{{", "}}"):
            segs.append((m.group()[0], None))
        else:
            typ, method = FIELDS[m.group(1)]
            segs.append((getattr(f, method)(), typ))
        pos = m.end()
    if pos < len(template):
        segs.append((template[pos:], None))
    return segs


def make_sample(f: Fakes, kind: str | None = None, n_templates: int = 2, split: str = "all") -> Sample:
    """split: "train"은 HOLDOUT을 빼고, "holdout"은 HOLDOUT만 쓴다. "all"은 기존 동작(같은 시드면 같은 결과)."""
    kind = kind or f.r.choice(list(TEMPLATES))
    pool = template_ids(kind, split)
    lines: list[list[tuple[str, str | None]]] = []
    chosen = f.r.sample(pool, k=min(n_templates, len(pool)))
    for tpl in (TEMPLATES[kind][i] for i in chosen):
        lines += render_lines(tpl, f)
        lines.append([("", None)])
    return finalize(Sample(kind=kind, lines=lines[:-1], templates=[f"{kind}/{i}" for i in chosen]))


def render_lines(raw_lines: list[str], f: Fakes) -> list[list[tuple[str, str | None]]]:
    lines: list[list[tuple[str, str | None]]] = []
    for raw in raw_lines:
        if raw == "{pem}":  # 다중 라인 스팬: 본문 라인마다 같은 타입 세그먼트. BEGIN·END 머리줄은 비밀이 아니다
            pem = f.private_key_lines()   # (2026-10-27부터 정답에서 뺀다 — 실화면 평가셋 라벨·탐지 규칙과 같은 정의)
            lines += [[(pem[0], None)]] + [[(l, "private_key")] for l in pem[1:-1]] + [[(pem[-1], None)]]
        else:
            lines.append(_render_line(raw, f))
    return lines


def finalize(sample: Sample) -> Sample:
    """세그먼트에서 text와 문자 스팬을 계산한다. 연속 라인의 같은 타입(PEM)은 한 스팬으로 잇는다."""
    text, spans, pos = [], [], 0
    for i, line in enumerate(sample.lines):
        for seg, typ in line:
            if typ:
                whole_line = len(line) == 1
                if whole_line and spans and spans[-1][2] == typ and spans[-1][1] == pos - 1 and spans[-1][3]:
                    spans[-1] = (spans[-1][0], pos + len(seg), typ, True)
                else:
                    spans.append((pos, pos + len(seg), typ, whole_line))
            text.append(seg)
            pos += len(seg)
        if i < len(sample.lines) - 1:
            text.append("\n")
            pos += 1
    sample.text = "".join(text)
    sample.spans = [(s, e, t) for s, e, t, _ in spans]
    return sample
