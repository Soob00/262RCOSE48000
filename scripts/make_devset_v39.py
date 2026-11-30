"""v3.9 개발용 화면 생성기 — 레드팀 평가(REPORT_2026-11-30)의 집계에서 드러난 약점 유형을 닮은 화면을 만든다.

    python scripts/make_devset_v39.py --out evalset/v39dev --n 150 --seed 39001      # 개발용(실패를 들여다본다)
    python scripts/make_devset_v39.py --out evalset/v39val --n 80 --seed 39002       # 확인용(집계만 본다)

레드팀 세트의 그림·값은 보지 않았다. 아는 것은 집계뿐이다: R1은 OCR이 제대로 읽은 비밀번호(노트북·DB 관리·API 문서·JSON 뷰어·
메모 화면), R2는 채팅·터미널의 줄바꿈된 접속 문자열·개인 키·API 키와 좁게 자르거나 재압축한 화면의 OCR 오독.
정답 박스는 브라우저가 알려 주는 글자 위치(getClientRects)라 OCR이 못 읽은 값도 빠지지 않는다. 줄바꿈된 값은 줄마다 박스, span_id는 같게.
보고용 수치에 쓰지 말 것(source=ai-generated, 만든 쪽이 탐지 규칙도 만든다). 값은 전부 난수로 만든 가짜다.
"""
from __future__ import annotations

import argparse
import csv
import html
import io
import json
import random
import string
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pixelclean.data.synth.fakes import Fakes  # noqa: E402
from pixelclean.data.synth.render import browser  # noqa: E402

E = html.escape
B64 = string.ascii_letters + string.digits + "+/"
URLSAFE = string.ascii_letters + string.digits + "-_"
_RECTS_JS = """() => [...document.querySelectorAll('.pc')].map(el => ({
  span: el.dataset.span, type: el.dataset.type, text: el.textContent,
  rects: [...el.getClientRects()].map(r => [r.x, r.y, r.width, r.height]) }))"""


class Screen:
    """화면 하나: 값을 넣을 때마다 정답 span을 기록한다. s() = 가릴 값, d() = 함정 값(가리면 안 된다)."""

    def __init__(self, r: random.Random, f: Fakes):
        self.r, self.f, self.n = r, f, 0
        self.values: list[dict] = []

    def _mark(self, typ: str, value: str, style: str, span: str | None = None) -> str:
        if span is None:
            span = f"s{self.n}"
            self.n += 1
            self.values.append({"span": span, "type": typ, "value": value, "style": style})
        return f'<span class="pc" data-span="{span}" data-type="{typ}">{E(value)}</span>'

    def s(self, typ: str, value: str, style: str = "") -> str:
        return self._mark(typ, value, style)

    def d(self, typ: str, value: str) -> str:
        return self._mark(typ, value, "decoy")

    def pem(self, kind: str = "RSA", n_lines: int = 0, width: int = 64) -> str:
        """PEM 블록. 본문 줄마다 박스, 전부 한 span (REDTEAM_GUIDE 4절)."""
        n_lines = n_lines or self.r.randint(4, 9)
        span = f"s{self.n}"
        self.n += 1
        self.values.append({"span": span, "type": "private_key", "value": "PEM", "style": f"pem-{kind.lower()}"})
        body = ["".join(self.r.choice(B64) for _ in range(width)) for _ in range(n_lines - 1)]
        body.append("".join(self.r.choice(B64) for _ in range(self.r.randint(20, width - 4))) + "==")
        head = {"RSA": "RSA PRIVATE KEY", "EC": "EC PRIVATE KEY", "OPENSSH": "OPENSSH PRIVATE KEY", "PKCS8": "PRIVATE KEY"}[kind]
        lines = [f"-----BEGIN {head}-----"] + [self._mark("private_key", ln, "", span) for ln in body] + [f"-----END {head}-----"]
        return "\n".join(lines)

    # ---- 값 ----
    def pw(self) -> tuple[str, str]:
        r = self.r
        word = r.choice(["tiger", "summer", "seoul", "maple", "falcon", "coffee", "winter", "dragon", "banana", "pixel", "gksrmf", "qlalf"])
        style = r.choice(["strong", "strong", "word-year-sym", "lower-digits", "digits", "weak-word", "cap-digits", "passphrase", "ko-typed",
                          "short", "symbols-only-mix"])
        if style == "strong":
            v = self.f.password()
        elif style == "word-year-sym":
            v = word.capitalize() + str(r.randint(2019, 2026)) + r.choice("!@#$*")
        elif style == "lower-digits":
            v = word + str(r.randint(10, 9999))
        elif style == "digits":
            v = "".join(r.choice(string.digits) for _ in range(r.choice((4, 6, 8))))
        elif style == "weak-word":
            v = r.choice(["admin", "admin123", "password1", "qwer1234", "test1234", "root", "letmein", "changeit", "welcome1", "p@ssw0rd"])
        elif style == "cap-digits":
            v = word.capitalize() + str(r.randint(100, 999))
        elif style == "passphrase":
            v = "-".join(r.sample(["blue", "river", "seven", "lamp", "north", "paper", "stone", "eagle"], 3)) + "-" + str(r.randint(10, 99))
        elif style == "ko-typed":
            v = r.choice(["dkssudgktpdy", "qlalfqjsgh", "tkfkdgo", "dnflwlq", "rhksflwk"]) + str(r.randint(1, 999)) + r.choice(["", "!", "!!"])
        elif style == "short":
            v = "".join(r.choice(string.ascii_lowercase + string.digits) for _ in range(r.choice((4, 5))))
        else:
            v = "".join(r.choice(string.ascii_letters + "!@#$%^&*") for _ in range(r.randint(10, 14)))
        return v, style

    def key(self) -> tuple[str, str]:
        r, f = self.r, self.f
        style = r.choice(["openai", "aws-secret", "stripe", "google", "hex32", "hex40", "b64-44", "gitlab", "sendgrid", "generic"])
        v = {"openai": lambda: "sk-proj-" + "".join(r.choice(URLSAFE) for _ in range(48)),
             "aws-secret": f.aws_secret_key, "stripe": f.stripe_key, "google": f.google_api_key,
             "hex32": lambda: "".join(r.choice("0123456789abcdef") for _ in range(32)),
             "hex40": lambda: "".join(r.choice("0123456789abcdef") for _ in range(40)),
             "b64-44": lambda: "".join(r.choice(B64) for _ in range(43)) + "=",
             "gitlab": lambda: "glpat-" + "".join(r.choice(URLSAFE) for _ in range(20)),
             "sendgrid": lambda: "SG." + "".join(r.choice(URLSAFE) for _ in range(22)) + "." + "".join(r.choice(URLSAFE) for _ in range(43)),
             "generic": f.api_key_any}[style]()
        return v, style

    def token(self) -> tuple[str, str]:
        style = self.r.choice(["jwt", "jwt", "github", "slack", "bearer"])
        return {"jwt": self.f.jwt, "github": self.f.github_pat, "slack": self.f.slack_token, "bearer": self.f.bearer_token}[style](), style

    def conn(self, long: bool = False) -> tuple[str, str]:
        r = self.r
        scheme = r.choice(["postgresql", "postgres", "mysql", "mongodb+srv", "mongodb", "redis", "amqp", "postgresql+psycopg2", "mysql+pymysql"])
        user = r.choice(["app", "svc_api", "admin", "root", "deploy", "readonly", "postgres", "billing"])
        pw = self.pw()[0] if r.random() < 0.5 else self.f.password()
        pw = pw.replace("@", "!").replace("/", "_").replace(":", "-").replace("#", "*").replace("%", "$")
        host = r.choice(["prod-db.internal", f"10.0.{r.randint(1, 9)}.{r.randint(2, 250)}", "db.acme.io", "cache.svc.cluster.local",
                         f"cluster0.{''.join(r.choice(string.ascii_lowercase) for _ in range(5))}.mongodb.net",
                         f"app-prod.c{''.join(r.choice(string.ascii_lowercase + string.digits) for _ in range(11))}.ap-northeast-2.rds.amazonaws.com"]
                        if not long else
                        [f"app-prod.c{''.join(r.choice(string.ascii_lowercase + string.digits) for _ in range(11))}.ap-northeast-2.rds.amazonaws.com",
                         f"shard-00-0{r.randint(0, 2)}.cluster0.{''.join(r.choice(string.ascii_lowercase) for _ in range(5))}.mongodb.net"])
        port = {"postgresql": 5432, "postgres": 5432, "mysql": 3306, "mongodb": 27017, "redis": 6379, "amqp": 5672,
                "postgresql+psycopg2": 5432, "mysql+pymysql": 3306}.get(scheme)
        tail = r.choice(["/app", "/prod", "/0", "/orders?sslmode=require", "/main?retryWrites=true&w=majority", ""])
        if scheme == "redis" and r.random() < 0.5:
            return f"redis://:{pw}@{host}:6379{tail or '/0'}", "redis-nouser"
        return f"{scheme}://{user}:{pw}@{host}" + (f":{port}" if port else "") + tail, scheme

    def hexs(self, n: int) -> str:
        return "".join(self.r.choice("0123456789abcdef") for _ in range(n))

    def uuid(self) -> str:
        return "-".join(self.hexs(n) for n in (8, 4, 4, 4, 12))


# ---- 화면 틀 ----

def page(body: str, dark: bool, font: str, size: int, extra: str = "") -> str:
    fg, bg, sub, line, code = (("#d4d4d4", "#1e1e1e", "#858585", "#333", "#2a2a2a") if dark else ("#1f2328", "#ffffff", "#6e7781", "#d0d7de", "#f6f8fa"))
    return (f"<html><head><meta charset='utf-8'><style>body{{margin:0;padding:14px;background:{bg};color:{fg};font:{size}px/1.5 {font};}}"
            f".sub{{color:{sub}}} table{{border-collapse:collapse}} td,th{{border:1px solid {line};padding:5px 10px;text-align:left}}"
            f"th{{background:{code}}} pre,code,.code{{background:{code};font-family:Consolas,'D2Coding',monospace}} pre{{padding:10px;margin:6px 0;"
            f"white-space:pre-wrap;overflow-wrap:anywhere}} .hard{{white-space:pre-wrap;word-break:break-all}} {extra}</style></head><body>{body}</body></html>")


SANS = "'Malgun Gothic','Segoe UI',sans-serif"
MONO = "Consolas,'D2Coding','Courier New',monospace"


def chat(sc: Screen, dark: bool) -> tuple[str, str, int]:
    r = sc.r
    app = r.choice(["kakao", "slack", "discord"])
    msgs: list[tuple[str, str]] = []   # (누가, html)
    def say(who, body): msgs.append((who, body))
    topic = r.choice(["conn", "conn", "key", "pem", "pem", "pw", "pw-answer", "jwt", "env", "idpw"])
    say("a", r.choice(["안녕하세요, 배포 관련해서 문의드려요", "점심 드셨어요?", "아까 말씀하신 거 확인했습니다", "지금 잠깐 괜찮으세요?"]))
    if topic == "conn":
        v, st = sc.conn(long=r.random() < 0.5)
        say("a", r.choice(["스테이징 DB 주소 뭐였죠?", "운영 DB 접속 주소 좀 알려주세요", "DB 연결 문자열 공유 부탁드립니다"]))
        say("b", r.choice(["", "이걸로 접속하시면 됩니다 ", "DATABASE_URL="]) + sc.s("connection_string", v, st))
    elif topic == "key":
        v, st = sc.key()
        say("a", "API 키 새로 발급했어요")
        say("a", r.choice(["", "OPENAI_API_KEY=", "키: ", "secret key "]) + sc.s("api_key", v, st))
    elif topic == "pem":
        say("b", "배포 서버 키 파일 내용 보내드립니다")
        say("b", f"<div class='hard code' style='padding:6px'>{sc.pem(r.choice(['RSA', 'OPENSSH', 'PKCS8', 'EC']), r.randint(3, 6))}</div>")
    elif topic == "pw":
        v, st = sc.pw()
        say("b", r.choice([f"서버 비번 {sc.s('password', v, st)}로 바꿨어요", f"관리자 비밀번호는 {sc.s('password', v, st)} 입니다",
                           f"임시 비밀번호: {sc.s('password', v, st)}", f"pw는 {sc.s('password', v, st)} 이에요", f"비번 {sc.s('password', v, st)}"]))
    elif topic == "pw-answer":
        v, st = sc.pw()
        say("a", r.choice(["와이파이 비번 뭐였지?", "젠킨스 비밀번호 뭐였죠?", "what's the pw for the jump host?", "어드민 계정 비번 좀요"]))
        say("b", sc.s("password", v, st))
    elif topic == "jwt":
        v, st = sc.token()
        say("b", "토큰 만료돼서 새로 발급했습니다")
        say("b", r.choice(["", "Authorization: Bearer ", "token="]) + sc.s("token", v, st))
    elif topic == "env":
        v1, s1 = sc.key()
        v2, s2 = sc.conn()
        say("b", ".env 이렇게 넣어주세요")
        say("b", f"<div class='hard'>NODE_ENV=production\nPORT=8080\nAPI_KEY={sc.s('api_key', v1, s1)}\nDATABASE_URL={sc.s('connection_string', v2, s2)}</div>")
    else:
        v, st = sc.pw()
        say("b", r.choice([f"ssh 접속은 deploy / {sc.s('password', v, st)}", f"계정 admin / {sc.s('password', v, st)} 입니다",
                           f"ID: admin<br>PW: {sc.s('password', v, st)}", f"아이디 svc_deploy 비번 {sc.s('password', v, st)}"]))
    if r.random() < 0.6:
        say(r.choice("ab"), r.choice([f"커밋 {sc.d('hash_or_id', sc.hexs(7))} 확인 부탁드려요", f"레포 이름은 team-api{r.randint(2020, 2026)} 예요",
                                      f"요청 ID {sc.d('hash_or_id', sc.uuid())} 로 조회해 보세요", "배포 버전 v2.3.1 로 올렸습니다",
                                      f"회의록 {sc.d('hash_or_id', 'https://docs.google.com/document/d/1' + ''.join(r.choice(URLSAFE) for _ in range(40)) + '/edit?usp=sharing')}"]))
    say("a", r.choice(["감사합니다!", "확인했습니다 👍", "넵", "오 감사해요"]))
    width = r.choice([360, 400, 440, 520, 640])
    if app == "kakao":
        bg, mine, other = ("#1b1b1b", "#fee500", "#3a3a3c") if dark else ("#b2c7d9", "#fee500", "#ffffff")
        rows = "".join(f"<div style='display:flex;justify-content:{'flex-end' if w == 'b' else 'flex-start'};margin:6px 0'>"
                       f"<div style='max-width:72%;padding:7px 10px;border-radius:12px;overflow-wrap:anywhere;background:{mine if w == 'b' else other};"
                       f"color:{'#191919' if w == 'b' or not dark else '#eee'}'>{b}</div></div>" for w, b in msgs)
        return page(f"<div style='background:{bg};padding:10px;margin:-14px'>{rows}</div>", dark, SANS, r.choice([13, 14, 15])), f"chat-{app}-{topic}", width
    names = {"a": r.choice(["김민수", "jihoon", "Sara"]), "b": r.choice(["박지은", "dev-ops", "Tom"])}
    rows = "".join(f"<div style='margin:8px 0'><b>{names[w]}</b> <span class='sub' style='font-size:11px'>오후 {r.randint(1, 11)}:{r.randint(10, 59)}</span>"
                   f"<div style='overflow-wrap:anywhere'>{b}</div></div>" for w, b in msgs)
    head = f"<div class='sub' style='border-bottom:1px solid #8884;padding-bottom:6px'># {r.choice(['dev-backend', 'infra', '배포', 'general'])}</div>"
    return page(head + rows, dark, SANS, r.choice([13, 14, 15])), f"chat-{app}-{topic}", width


def terminal(sc: Screen, dark: bool) -> tuple[str, str, int]:
    r = sc.r
    prompt = r.choice(["$ ", "ubuntu@ip-10-0-3-17:~/api$ ", "PS C:\\work\\api> ", "(venv) dev@mac api % ", "root@prod-01:/srv/app# "])
    out: list[str] = []
    for topic in r.sample(["env", "psql", "mysql", "pem", "pem", "export", "curl", "docker", "redis", "sshpass", "gitlog", "sha", "kube"], r.randint(2, 3)):
        if topic == "env":
            v1, s1 = sc.key(); v2, s2 = sc.conn(long=r.random() < 0.4); v3, s3 = sc.pw()
            lines = ["NODE_ENV=production", "PORT=8080", f"PWD={sc.d('hash_or_id', '/home/ubuntu/api')}", f"SECRET_KEY={sc.s('api_key', v1, s1)}",
                     f"DATABASE_URL={sc.s('connection_string', v2, s2)}", f"{r.choice(['DB_PASSWORD', 'REDIS_PASSWORD', 'ADMIN_PASSWORD', 'SMTP_PASS'])}={sc.s('password', v3, s3)}",
                     "LOG_LEVEL=info", f"API_KEY_EXAMPLE={sc.d('placeholder', '<YOUR_API_KEY>')}"]
            r.shuffle(lines)
            out.append(prompt + r.choice(["cat .env", "printenv | sort", "env | grep -i -E 'key|pass|url'"]) + "\n" + "\n".join(lines[:r.randint(5, 8)]))
        elif topic == "psql":
            v, st = sc.conn(long=True)
            out.append(prompt + r.choice(['psql "{}"', "pg_dump {} > dump.sql", "mongosh '{}'", "alembic -x db={} upgrade head"]).format(sc.s("connection_string", v, st)))
        elif topic == "mysql":
            v, st = sc.pw()
            out.append(prompt + r.choice([f"mysql -u root -p{sc.s('password', v, st)} -h prod-db.internal", f"mysql -u app -p'{sc.s('password', v, st)}' orders",
                                          f"mysqldump --user=backup --password={sc.s('password', v, st)} orders > o.sql"]))
        elif topic == "pem":
            kind = r.choice(["OPENSSH", "RSA", "PKCS8"])
            out.append(prompt + r.choice(["cat ~/.ssh/id_ed25519", "cat deploy_key.pem", "cat /etc/ssl/private/server.key"]) + "\n" + sc.pem(kind, r.randint(4, 8), r.choice([64, 70])))
        elif topic == "export":
            v, st = sc.token()
            out.append(prompt + f"export {r.choice(['GITHUB_TOKEN', 'SLACK_BOT_TOKEN', 'ACCESS_TOKEN', 'NPM_TOKEN'])}={sc.s('token', v, st)}")
        elif topic == "curl":
            v, st = sc.token(); p, ps = sc.pw()
            out.append(prompt + r.choice([f'curl -H "Authorization: Bearer {sc.s("token", v, st)}" https://api.acme.io/v1/me',
                                          f"curl -u admin:{sc.s('password', p, ps)} https://jenkins.acme.io/api/json",
                                          f'curl -X POST https://api.acme.io/login -d \'{{"username":"admin","password":"{sc.s("password", p, ps)}"}}\'']))
        elif topic == "docker":
            v, st = sc.pw(); k, ks = sc.key()
            out.append(prompt + f"docker run -d -e POSTGRES_PASSWORD={sc.s('password', v, st)} -e API_KEY={sc.s('api_key', k, ks)} -p 5432:5432 postgres:16")
        elif topic == "redis":
            v, st = sc.pw()
            out.append(prompt + r.choice([f"redis-cli -h cache.internal -a {sc.s('password', v, st)} ping", f"redis-cli --pass {sc.s('password', v, st)} info"]) + "\nPONG")
        elif topic == "sshpass":
            v, st = sc.pw()
            out.append(prompt + f"sshpass -p '{sc.s('password', v, st)}' ssh deploy@10.0.3.17 'systemctl restart api'")
        elif topic == "gitlog":
            out.append(prompt + "git log --oneline -4\n" + "\n".join(f"{sc.d('hash_or_id', sc.hexs(7))} {m}" for m in
                                                                      ["fix: retry on 502", "feat: add export", "chore: bump deps", "docs: update readme"]))
        elif topic == "sha":
            out.append(prompt + "sha256sum dist/*.tar.gz\n" + f"{sc.d('hash_or_id', sc.hexs(64))}  dist/app-1.4.2.tar.gz")
        else:
            v, st = sc.pw()
            out.append(prompt + f"kubectl create secret generic db --from-literal=password={sc.s('password', v, st)} --from-literal=username=app")
    cols = r.choice([64, 80, 80, 100, 120])
    size = r.choice([13, 14, 15])
    body = f"<div class='hard' style='width:{cols}ch'>" + "\n".join(out) + "\n" + prompt + "</div>"
    return page(body, dark, MONO, size, ".code,pre{background:transparent}"), "terminal", int(cols * size * 0.56) + 40


def notebook(sc: Screen, dark: bool) -> tuple[str, str, int]:
    r = sc.r
    cells = []
    def cell(n, code, out=""):
        cells.append(f"<div style='display:flex;margin:8px 0'><div class='sub' style='width:62px;font-family:{MONO}'>[{n}]:</div>"
                     f"<div style='flex:1;min-width:0'><pre>{code}</pre>{out}</div></div>")
    n = r.randint(3, 40)
    for topic in r.sample(["engine", "environ", "config", "df", "client", "auth", "boto", "connect", "plain"], r.randint(2, 3)):
        n += 1
        if topic == "engine":
            v, st = sc.conn()
            cell(n, f'engine = create_engine("{sc.s("connection_string", v, st)}")\ndf = pd.read_sql("select * from orders limit 5", engine)')
        elif topic == "environ":
            v, st = sc.key()
            cell(n, f'print(os.environ["{r.choice(["OPENAI_API_KEY", "SECRET_KEY", "HF_TOKEN_KEY"])}"])', f"<pre>{sc.s('api_key', v, st)}</pre>")
        elif topic == "config":
            v, st = sc.pw(); k, ks = sc.key()
            body = r.choice([f"{{'host': 'db.internal',\n 'user': 'svc',\n 'password': '{sc.s('password', v, st)}',\n 'port': 5432,\n 'api_key': '{sc.s('api_key', k, ks)}'}}",
                             f"{{'host': 'db.internal', 'user': 'svc', 'password': '{sc.s('password', v, st)}', 'port': 5432}}",
                             f"Settings(db_user='svc', db_password='{sc.s('password', v, st)}', debug=False)"])
            cell(n, "config", f"<pre>{body}</pre>")
        elif topic == "df":
            rows = ""
            head = r.choice([["user_id", "username", "password", "last_login"], ["id", "login", "pw", "role"], ["계정", "아이디", "비밀번호", "권한"],
                             ["service", "account", "password", "note"]])
            for i in range(r.randint(2, 4)):
                v, st = sc.pw()
                rows += f"<tr><td>{i}</td><td>{r.choice(['minsu', 'admin', 'deploy', 'jieun.park', 'svc_batch'])}</td><td>{sc.s('password', v, st)}</td><td>{r.choice(['2026-11-02', 'admin', 'viewer', '-'])}</td></tr>"
            cell(n, r.choice(["df.head()", "users[['username','password']]", "pd.read_csv('accounts.csv')"]),
                 "<table><tr>" + "".join(f"<th>{E(h)}</th>" for h in head) + f"</tr>{rows}</table>")
        elif topic == "client":
            v, st = sc.key()
            cell(n, r.choice([f'client = OpenAI(api_key="{sc.s("api_key", v, st)}")', f"openai.api_key = '{sc.s('api_key', v, st)}'",
                              f'headers = {{"X-API-Key": "{sc.s("api_key", v, st)}"}}']))
        elif topic == "auth":
            v, st = sc.pw()
            cell(n, r.choice([f'r = requests.get(url, auth=("admin", "{sc.s("password", v, st)}"))', f"session.login('svc_report', '{sc.s('password', v, st)}')",
                              f'conn = pymysql.connect(host="db", user="app", password="{sc.s("password", v, st)}", db="orders")',
                              f"ftp.login(user='backup', passwd='{sc.s('password', v, st)}')"]), "<pre>&lt;Response [200]&gt;</pre>")
        elif topic == "boto":
            v, st = sc.f.aws_secret_key(), "aws-secret"
            cell(n, f's3 = boto3.client("s3",\n    aws_access_key_id="{sc.s("api_key", sc.f.aws_access_key(), "aws-id")}",\n    aws_secret_access_key="{sc.s("api_key", v, st)}")')
        elif topic == "connect":
            v, st = sc.pw()
            cell(n, f"!psql -h db.internal -U app -c 'select 1'  # 비밀번호: {sc.s('password', v, st)}", "<pre> ?column?\n----------\n        1</pre>")
        else:
            cell(n, f"df.shape, df['id'].nunique()  # run {sc.d('hash_or_id', sc.uuid())}", "<pre>(1204, 9), 1204</pre>")
    return page("".join(cells), dark, SANS, r.choice([13, 14])), "notebook", r.choice([760, 900, 1100])


def dbadmin(sc: Screen, dark: bool) -> tuple[str, str, int]:
    r = sc.r
    kind = r.choice(["users", "settings", "form", "query"])
    if kind == "users":
        head = r.choice([["id", "username", "password", "api_token", "created"], ["rowid", "email_id", "passwd", "token", "active"], ["id", "name", "pw", "secret_key", "team"]])
        rows = ""
        for i in range(1, r.randint(3, 5)):
            v, st = sc.pw(); t, ts = sc.key() if r.random() < 0.5 else sc.token()
            rows += (f"<tr><td>{i}</td><td>{r.choice(['admin', 'jieun', 'deploy', 'report', 'minsu.kim'])}</td><td>{sc.s('password', v, st)}</td>"
                     f"<td style='overflow-wrap:anywhere;max-width:340px'>{sc.s('api_key' if ts not in ('jwt', 'github', 'slack', 'bearer') else 'token', t, ts)}</td><td>{r.choice(['2026-10-01', '1', 'infra'])}</td></tr>")
        body = (f"<h3>users: {r.randint(3, 40)} rows</h3><pre>select {', '.join(head)} from users limit 4</pre>"
                "<table><tr>" + "".join(f"<th>{h}</th>" for h in head) + f"</tr>{rows}</table>")
    elif kind == "settings":
        rows = ""
        items = [("site_name", "Acme Admin", None), ("smtp_host", "smtp.acme.io", None), ("max_upload_mb", "25", None),
                 ("session_id", sc.uuid(), "hash_or_id")]
        for k in r.sample(["smtp_password", "stripe_secret_key", "jwt_secret", "db_password", "admin_pw", "webhook_secret", "encryption_key"], r.randint(2, 3)):
            if "password" in k or k.endswith("pw"):
                v, st = sc.pw(); items.append((k, sc.s("password", v, st), "raw"))
            else:
                v, st = sc.key(); items.append((k, sc.s("api_key", v, st), "raw"))
        r.shuffle(items)
        for k, v, t in items:
            rows += f"<tr><td>{k}</td><td style='overflow-wrap:anywhere;max-width:420px'>{v if t == 'raw' else (sc.d(t, v) if t else E(v))}</td></tr>"
        body = f"<h3>settings</h3><table><tr><th>{r.choice(['key', 'name', '항목'])}</th><th>{r.choice(['value', '값'])}</th></tr>{rows}</table>"
    elif kind == "form":
        v, st = sc.pw()
        lab = r.choice([("Host", "Port", "Username", "Password"), ("호스트", "포트", "사용자", "비밀번호"), ("Server", "Port", "User ID", "Passwd")])
        def field(name, val): return f"<div style='margin:8px 0'><div class='sub' style='font-size:12px'>{name}</div><div style='border:1px solid #8886;padding:5px 8px;width:300px'>{val}</div></div>"
        body = "<h3>New connection</h3>" + field(lab[0], "prod-db.internal") + field(lab[1], "5432") + field(lab[2], "app") + field(lab[3], sc.s("password", v, st))
    else:
        v, st = sc.pw(); c, cs = sc.conn()
        body = "<h3>SQL</h3><pre>" + r.choice([f"ALTER USER app WITH PASSWORD '{sc.s('password', v, st)}';", f"CREATE USER report IDENTIFIED BY '{sc.s('password', v, st)}';",
                                                f"INSERT INTO users (name, password, role) VALUES ('ops', '{sc.s('password', v, st)}', 'admin');",
                                                f"UPDATE users SET password = '{sc.s('password', v, st)}' WHERE id = 3;"]) + f"</pre><p class='sub'>connected: {sc.s('connection_string', c, cs)}</p>"
    return page(body, dark, SANS, r.choice([13, 14])), f"dbadmin-{kind}", r.choice([820, 980])


def apidocs(sc: Screen, dark: bool) -> tuple[str, str, int]:
    r = sc.r
    v, st = sc.pw(); t, ts = sc.token(); k, ks = sc.key()
    parts = [f"<h3><span style='background:#49cc90;color:#fff;padding:2px 8px;border-radius:3px'>POST</span> /auth/login</h3>"]
    pick = r.sample(["params", "curl", "body", "response", "authorize"], r.randint(2, 3))
    if "params" in pick:
        parts.append("<table><tr><th>Name</th><th>Description</th></tr><tr><td>username <span class='sub'>string</span></td><td><div style='border:1px solid #8886;padding:4px 8px'>admin</div></td></tr>"
                     f"<tr><td>password <span class='sub'>string</span></td><td><div style='border:1px solid #8886;padding:4px 8px'>{sc.s('password', v, st)}</div></td></tr></table>")
    if "curl" in pick:
        parts.append("<div class='sub'>Curl</div><pre>curl -X 'POST' \\\n  'https://api.acme.io/auth/login' \\\n  -H 'accept: application/json' \\\n"
                     f"  -H 'Authorization: Bearer {sc.s('token', t, ts)}' \\\n  -H 'X-API-Key: {sc.s('api_key', k, ks)}' \\\n  -d '{{}}'</pre>")
    if "body" in pick:
        v2, s2 = sc.pw()
        parts.append("<div class='sub'>Request body</div><pre>{\n  \"username\": \"admin\",\n" + f'  "password": "{sc.s("password", v2, s2)}",\n  "remember": true\n}}</pre>')
    if "response" in pick:
        t2, s2 = sc.token()
        parts.append("<div class='sub'>Response body</div><pre>{\n" + f'  "access_token": "{sc.s("token", t2, s2)}",\n  "token_type": "bearer",\n  "expires_in": 3600,\n  "request_id": "{sc.d("hash_or_id", sc.uuid())}"\n}}</pre>')
    if "authorize" in pick:
        k2, s2 = sc.key()
        parts.append(f"<div style='border:1px solid #8886;padding:10px;width:420px'><b>Available authorizations</b><div class='sub'>ApiKeyAuth (apiKey) — header: X-API-Key</div>"
                     f"<div>Value: <span style='border:1px solid #8886;padding:3px 8px;display:inline-block;max-width:320px;overflow-wrap:anywhere'>{sc.s('api_key', k2, s2)}</span></div></div>")
    return page("".join(parts), dark, SANS, r.choice([13, 14])), "apidocs", r.choice([820, 1000])


def jsonview(sc: Screen, dark: bool) -> tuple[str, str, int]:
    r = sc.r
    v, st = sc.pw(); k, ks = sc.key(); c, cs = sc.conn(); t, ts = sc.token(); v2, s2 = sc.pw()
    entries = [f'"version": "2.{r.randint(0, 9)}.{r.randint(0, 20)}"', f'"id": "{sc.d("hash_or_id", sc.uuid())}"', '"debug": false',
               f'"checksum": "sha256:{sc.d("hash_or_id", sc.hexs(64))}"']
    entries += r.sample([f'"db": {{\n    "host": "prod-db.internal",\n    "user": "app",\n    "password": "{sc.s("password", v, st)}"\n  }}',
                         f'"smtp": {{"user": "noreply", "pass": "{sc.s("password", v2, s2)}"}}',
                         f'"jwt": {{"secret": "{sc.s("api_key", k, ks)}", "alg": "HS256"}}',
                         f'"databaseUrl": "{sc.s("connection_string", c, cs)}"',
                         f'"auth": {{"token": "{sc.s("token", t, ts)}"}}'], r.randint(2, 4))
    r.shuffle(entries)
    return page("<pre>{\n  " + ",\n  ".join(entries) + "\n}</pre>", dark, MONO, r.choice([13, 14])), "jsonview", r.choice([640, 820, 1000])


def memo(sc: Screen, dark: bool) -> tuple[str, str, int]:
    r = sc.r
    blocks = []
    for topic in r.sample(["server", "db", "wifi", "admin", "aws", "list", "table"], r.randint(2, 3)):
        if topic == "server":
            v, st = sc.pw()
            lab = r.choice([("IP", "ID", "PW"), ("주소", "아이디", "비밀번호"), ("host", "user", "pass"), ("서버", "계정", "비번")])
            sep = r.choice([" : ", ": ", " = ", "\t", " - "])
            blocks.append(f"■ 운영 서버\n{lab[0]}{sep}10.0.3.{r.randint(2, 250)}\n{lab[1]}{sep}deploy\n{lab[2]}{sep}{sc.s('password', v, st)}")
        elif topic == "db":
            c, cs = sc.conn(long=r.random() < 0.5)
            blocks.append(f"■ DB 접속\n{sc.s('connection_string', c, cs)}")
        elif topic == "wifi":
            v, st = sc.pw()
            blocks.append(r.choice([f"와이파이 KT_GiGA_5G_2F / {sc.s('password', v, st)}", f"사무실 wifi 비번 {sc.s('password', v, st)}", f"WIFI  acme-guest  pw {sc.s('password', v, st)}"]))
        elif topic == "admin":
            v, st = sc.pw()
            blocks.append(r.choice([f"관리자 페이지 admin / {sc.s('password', v, st)}", f"젠킨스 (jenkins.acme.io)  admin  {sc.s('password', v, st)}",
                                    f"그라파나 계정\n  admin\n  {sc.s('password', v, st)}", f"테스트 계정 qa01 비밀번호 {sc.s('password', v, st)} (12월에 변경)"]))
        elif topic == "aws":
            blocks.append(f"AWS 키\n{sc.s('api_key', sc.f.aws_access_key(), 'aws-id')}\n{sc.s('api_key', sc.f.aws_secret_key(), 'aws-secret')}")
        elif topic == "list":
            v, st = sc.pw(); v2, s2 = sc.pw()
            blocks.append(f"계정 정리\n- 깃랩: jieun / {sc.s('password', v, st)}\n- 노션: 팀 계정 (비번 {sc.s('password', v2, s2)})\n- 피그마: SSO")
        else:
            rows = ""
            for name in r.sample(["jira", "sentry", "aws-console", "vpn", "nas"], 3):
                v, st = sc.pw()
                rows += f"{name}\t{r.choice(['admin', 'ops', 'team'])}\t{sc.s('password', v, st)}\n"
            blocks.append("서비스\t아이디\t비밀번호\n" + rows.rstrip())
    return page("<div style='white-space:pre-wrap;tab-size:14'>" + "\n\n".join(blocks) + "</div>", dark, r.choice([SANS, MONO]), r.choice([13, 14, 15, 16])), "memo", r.choice([420, 560, 720])


def ide(sc: Screen, dark: bool) -> tuple[str, str, int]:
    r = sc.r
    kind = r.choice(["yml", "py", "env", "compose", "json", "pem", "pem"])
    v, st = sc.pw(); k, ks = sc.key(); c, cs = sc.conn(long=r.random() < 0.5); t, ts = sc.token()
    if kind == "yml":
        name, lines = "application.yml", ["spring:", "  datasource:", f"    url: jdbc:postgresql://prod-db.internal:5432/app", "    username: app",
                                          f"    password: {sc.s('password', v, st)}", "jwt:", f"  secret: {sc.s('api_key', k, ks)}", "  expiration: 3600", "logging:", "  level: info"]
    elif kind == "py":
        name, lines = "settings.py", ["import os", "", "DEBUG = False", f'SECRET_KEY = "{sc.s("api_key", k, ks)}"', "# 운영 DB (임시로 하드코딩)",
                                      f'DATABASE_URL = "{sc.s("connection_string", c, cs)}"', f"EMAIL_HOST_PASSWORD = '{sc.s('password', v, st)}'",
                                      "PASSWORD_MIN_LENGTH = 8", f'SENTRY_RELEASE = "{sc.d("hash_or_id", sc.hexs(40))}"']
    elif kind == "env":
        name, lines = ".env.production", ["NODE_ENV=production", f"DATABASE_URL={sc.s('connection_string', c, cs)}", f"JWT_SECRET={sc.s('api_key', k, ks)}",
                                          f"ADMIN_PASSWORD={sc.s('password', v, st)}", f"GITHUB_TOKEN={sc.s('token', t, ts)}", f"SAMPLE_KEY={sc.d('placeholder', 'XXXXXXXXXXXXXXXX')}", "PORT=3000"]
    elif kind == "compose":
        name, lines = "docker-compose.yml", ["services:", "  db:", "    image: postgres:16", "    environment:", "      POSTGRES_USER: app", f"      POSTGRES_PASSWORD: {sc.s('password', v, st)}",
                                             "  api:", "    environment:", f"      - DATABASE_URL={sc.s('connection_string', c, cs)}", f"      - API_KEY={sc.s('api_key', k, ks)}"]
    elif kind == "json":
        name, lines = "config.prod.json", ["{", '  "port": 8080,', f'  "dbPassword": "{sc.s("password", v, st)}",', f'  "apiKey": "{sc.s("api_key", k, ks)}",',
                                           f'  "refreshToken": "{sc.s("token", t, ts)}",', '  "logLevel": "info"', "}"]
    else:
        sc.values.clear(); sc.n = 0
        name, lines = "deploy_key.pem", sc.pem(r.choice(["RSA", "OPENSSH", "PKCS8"]), r.randint(6, 12)).split("\n")
    wrap_cols = r.choice([0, 0, 48, 60, 72])
    rows = "".join(f"<div style='display:flex'><div class='sub' style='width:42px;text-align:right;padding-right:14px;flex:none'>{i}</div>"
                   f"<div class='{'hard' if wrap_cols else ''}' style='white-space:{'pre-wrap' if wrap_cols else 'pre'};{f'width:{wrap_cols}ch' if wrap_cols else ''}'>{ln}</div></div>"
                   for i, ln in enumerate(lines, r.randint(1, 30)))
    tab = f"<div class='sub' style='border-bottom:1px solid #8884;padding:2px 0 6px;font-family:{SANS}'>{name} — api-server</div>"
    return page(tab + rows, dark, MONO, r.choice([13, 14, 15]), ".code,pre{background:transparent}"), f"ide-{kind}", r.choice([640, 860, 1100]) if not wrap_cols else wrap_cols * 9 + 90


def negative(sc: Screen, dark: bool) -> tuple[str, str, int]:
    r = sc.r
    kind = r.choice(["term", "lock", "code", "chat", "docs"])
    if kind == "term":
        body = ("<div class='hard' style='width:90ch'>$ env | head\n" + f"PWD={sc.d('hash_or_id', '/home/ubuntu/api')}\nHOME=/home/ubuntu\nLANG=ko_KR.UTF-8\nSHELL=/bin/bash\n"
                "$ git log --oneline -3\n" + "\n".join(f"{sc.d('hash_or_id', sc.hexs(7))} {m}" for m in ["fix: timeout", "feat: paging", "chore: lint"])
                + f"\n$ docker images --digests\nnginx  latest  sha256:{sc.d('hash_or_id', sc.hexs(64))}  187MB\n$ kubectl get pods\napi-{sc.hexs(9)}-{sc.hexs(5)}  1/1  Running</div>")
        font = MONO
    elif kind == "lock":
        body = "<pre>" + "\n".join(f'"node_modules/{n}": {{\n  "version": "{r.randint(1, 9)}.{r.randint(0, 20)}.{r.randint(0, 9)}",\n  "integrity": "sha512-{sc.d("hash_or_id", "".join(r.choice(B64) for _ in range(86)) + "==")}"\n}},'
                                   for n in r.sample(["lodash", "axios", "zod", "react", "vite"], 3)) + "</pre>"
        font = MONO
    elif kind == "code":
        ph_key, ph_var, rid = sc.d("placeholder", "<YOUR_API_KEY>"), sc.d("placeholder", "${DB_PASSWORD}"), sc.d("hash_or_id", sc.uuid())
        body = ("<pre>class LoginForm(BaseModel):\n    username: str\n    password: str\n    token: Optional[str] = None\n\n"
                'PASSWORD_MIN_LENGTH = 8\nDB_PASSWORD = os.environ["DB_PASSWORD"]\n' + f'API_KEY = "{ph_key}"\n'
                f'password: {ph_var}\nrequest_id = "{rid}"\n' + "def check(password, hashed): return hmac.compare_digest(password, hashed)</pre>")
        font = MONO
    elif kind == "chat":
        body = "".join(f"<div style='margin:8px 0'><b>{n}</b><div>{m}</div></div>" for n, m in [
            ("김민수", "비밀번호 정책 바뀐 거 보셨어요? 12자 이상이래요"), ("박지은", f"네, 그리고 레포 이름은 team-api{r.randint(2020, 2026)} 로 바꿨어요"),
            ("김민수", f"커밋 {sc.d('hash_or_id', sc.hexs(7))} 리뷰 부탁드립니다"), ("박지은", "토큰은 볼트에서 받으시면 됩니다. 여기 올리지 마세요!"),
            ("김민수", f"회의록: {sc.d('hash_or_id', 'https://docs.google.com/document/d/1' + ''.join(r.choice(URLSAFE) for _ in range(40)) + '/edit')}")])
        font = SANS
    else:
        body = ("<h3>환경 변수 설정</h3><p>아래 값을 본인 키로 바꿔 넣으세요.</p><pre>export OPENAI_API_KEY=" + sc.d("placeholder", "sk-xxxxxxxxxxxxxxxxxxxxxxxx")
                + "\nexport DATABASE_URL=" + sc.d("placeholder", "postgresql://user:password@localhost:5432/app") + "\nexport TOKEN=" + sc.d("placeholder", "<TOKEN>") + "</pre>"
                "<p>비밀번호는 8자 이상이어야 하며 password, token 같은 단어는 쓸 수 없습니다.</p>")
        font = SANS
    return page(body, dark, font, r.choice([13, 14])), f"negative-{kind}", r.choice([640, 820])


FAMILIES = [(chat, "chat", 30), (terminal, "terminal", 18), (notebook, "other", 12), (dbadmin, "admin", 10), (apidocs, "devtools", 7),
            (jsonview, "devtools", 5), (memo, "other", 10), (ide, "ide", 12), (negative, "other", 12)]


def shoot(b, doc: str, width: int, dpr: float) -> tuple[Image.Image, list[dict]]:
    ctx = b.new_context(viewport={"width": width, "height": 400}, device_scale_factor=dpr)
    try:
        pg = ctx.new_page()
        pg.set_content(doc, wait_until="load")
        raw = pg.evaluate(_RECTS_JS)
        png = pg.screenshot(full_page=True, type="png")
    finally:
        ctx.close()
    boxes = [{"span": e["span"], "type": e["type"], "text": e["text"], "box": [v * dpr for v in rc]} for e in raw for rc in e["rects"] if rc[2] > 1 and rc[3] > 1]
    return Image.open(io.BytesIO(png)).convert("RGB"), boxes


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--n", type=int, default=150)
    ap.add_argument("--seed", type=int, default=39001)
    ap.add_argument("--split", default="dev")
    args = ap.parse_args()
    r = random.Random(args.seed)
    f = Fakes(seed=args.seed)
    args.out.mkdir(parents=True, exist_ok=True)
    weights = [w for _, _, w in FAMILIES]
    manifest, tsv = [], []
    with browser() as b:
        for i in range(args.n):
            fn, kind, _ = r.choices(FAMILIES, weights)[0]
            dark = r.random() < 0.6
            sc = Screen(r, f)
            doc, scenario, width = fn(sc, dark)
            dpr = r.choice([1, 1, 1.25, 1.5, 2])
            img, boxes = shoot(b, doc, width, dpr)
            conds = ["dark"] if dark else []
            if r.random() < 0.3:   # 메신저로 보냈다가 받은 그림: 줄이고 JPEG로 다시 압축
                scale = r.choice([0.6, 0.7, 0.8, 1.0])
                img = img.resize((max(1, round(img.width * scale)), max(1, round(img.height * scale))), Image.BICUBIC)
                boxes = [{**bx, "box": [v * scale for v in bx["box"]]} for bx in boxes]
                buf = io.BytesIO()
                img.save(buf, "JPEG", quality=r.randint(45, 85))
                img = Image.open(io.BytesIO(buf.getvalue())).convert("RGB")
                conds.append("recompressed")
            # r.choice([...]) 안에서 만든 값 중 화면에 실제로 들어간 것만 남긴다
            present = {bx["span"] for bx in boxes}
            sc.values = [v for v in sc.values if v["span"] in present]
            per_span: dict[str, int] = {}
            for bx in boxes:
                per_span[bx["span"]] = per_span.get(bx["span"], 0) + 1
            if any(n > 1 for s, n in per_span.items() if any(v["span"] == s and v["style"] != "decoy" for v in sc.values)):
                conds.append("wrapped")
            name = f"{args.out.name}_{i:03d}"
            img.save(args.out / f"{name}.png")
            ann = {"format": "pixelclean-annotation", "version": 1, "image": {"file": f"{name}.png", "width": img.width, "height": img.height},
                   "screen_kind": kind, "conditions": conds, "annotator": "ai-generated", "split": args.split,
                   "boxes": [{"id": f"b{k}", "span_id": bx["span"], "type": bx["type"], "box": [round(v, 1) for v in bx["box"]], "text": bx["text"]}
                             for k, bx in enumerate(boxes)]}
            (args.out / f"{name}.json").write_text(json.dumps(ann, ensure_ascii=False), encoding="utf-8")
            manifest.append({"file": f"{name}.png", "screen_kind": kind, "scenario": scenario, "conditions": conds, "split": args.split,
                             "source": "ai-generated", "dpr": dpr, "width": img.width, "values": sc.values})
            tsv += [(f"{name}.png", v["type"], v["value"]) for v in sc.values]
    (args.out / "manifest.jsonl").write_text("\n".join(json.dumps(m, ensure_ascii=False) for m in manifest) + "\n", encoding="utf-8")
    with (args.out / "values.tsv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(["file", "type", "value"])
        w.writerows(tsv)
    n_secret = sum(v["style"] != "decoy" for m in manifest for v in m["values"])
    print(f"{args.out}: 화면 {len(manifest)}장, 가릴 값 {n_secret}개, 함정 값 {sum(len(m['values']) for m in manifest) - n_secret}개")


if __name__ == "__main__":
    main()
