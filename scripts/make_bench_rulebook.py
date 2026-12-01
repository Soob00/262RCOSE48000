"""룰북 기준 잡음 벤치마크 생성기 — 룰북 표의 행마다 사례를 두고, 글자 크기·화면 종류·테마를 바꿔 실제로 렌더한다.

    python scripts/make_bench_rulebook.py --out evalset/bench_v1 --seed 31101
    python -m pixelclean.eval.evalset --dir evalset/bench_v1 --split all --modes full --dump out/bench_v1.jsonl --ocr-cache out/bench_v1_ko.json
    python scripts/bench_report.py --dir evalset/bench_v1 --dump out/bench_v1.jsonl

무엇을 재나: "룰북이 가리라고 한 값을, OCR이 실제로 내는 잡음 아래에서도 가리는가". 정답은 브라우저가 알려 주는 글자 위치라
사람 라벨이 필요 없고 얼마든지 다시 만들 수 있다. 봉인 세트를 건드리지 않고 OCR 전처리·후보 규칙을 고칠 때의 잣대로 쓴다.
한계: 화면 틀과 값은 만든 쪽이 정한 것이다(실제 화면의 다양성을 대신하지 못한다). 보고용 KPI가 아니다.
값은 전부 난수로 만든 가짜다. 사례 이름의 앞머리는 docs/RULEBOOK_TRACE.md의 룰북 행이다.
"""
from __future__ import annotations

import argparse
import json
import random
import string
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from make_devset_v39 import MONO, SANS, E, Screen, page, shoot  # noqa: E402
from pixelclean.data.synth.fakes import ALNUM, HEX, Fakes  # noqa: E402
from pixelclean.data.synth.render import browser  # noqa: E402

SIZES = [9, 11, 13, 16, 22, 30]   # 글자 크기(CSS px, 배율 1). 9~11은 작은 캡처, 22~30은 확대한 터미널
PER_SCREEN = 5


class Maker:
    """사례 하나를 화면 줄(HTML)로 만든다. s() = 가릴 값, d() = 가리면 안 되는 값. 사례 이름은 style 칸에 실어 보고서가 행별로 묶는다."""

    def __init__(self, sc: Screen, f: Fakes, r: random.Random):
        self.sc, self.f, self.r = sc, f, r

    def s(self, case: str, typ: str, value: str) -> str:
        return self.sc._mark(typ, value, case)

    def d(self, case: str, typ: str, value: str) -> str:
        return self.sc._mark(typ, value, "decoy:" + case)

    def strong(self) -> str:
        r = self.r
        word = r.choice(["Tiger", "Maple", "Falcon", "Winter", "Copper", "Harbor", "Quartz", "Cedar"])
        return f"{word}{r.choice('_@#')}{r.randint(100, 9999)}{r.choice('!$*')}{''.join(r.choice(string.ascii_lowercase) for _ in range(r.randint(0, 3)))}"

    def rand_pw(self) -> str:
        return self.f._s(ALNUM, self.r.randint(14, 24))


def cases() -> list[dict]:
    """(룰북 행 | 사례, 화면 종류 제한, 줄을 만드는 함수). 함수는 (Maker, 사례 이름) → 줄 HTML 또는 [(말하는 쪽, HTML)]."""
    A, P, D2, N, K = "API 키·토큰", "비밀번호", "비밀번호 D2", "접속 문자열 D1", "개인 키"
    c = []

    def add(row, name, fn, only=None):
        c.append({"case": f"{row} | {name}", "fn": fn, "only": only})

    add(A, "AWS 키", lambda m, k: "AWS_ACCESS_KEY_ID=" + m.s(k, "api_key", m.f.aws_access_key()))
    add(A, "GitHub 토큰", lambda m, k: "export GITHUB_TOKEN=" + m.s(k, "token", m.f.github_pat()))
    add(A, "Slack 토큰", lambda m, k: "SLACK_BOT_TOKEN=" + m.s(k, "token", m.f.slack_token()))
    add(A, "Stripe 키", lambda m, k: 'stripe.api_key = "' + m.s(k, "api_key", m.f.stripe_key()) + '"')
    add(A, "OpenAI 키", lambda m, k: "OPENAI_API_KEY=" + m.s(k, "api_key", "sk-proj-" + m.f._s(ALNUM, 48)))
    add(A, "JWT Bearer", lambda m, k: "Authorization: Bearer " + m.s(k, "token", m.f.jwt()))
    add(A, "키 이름 뒤 hex", lambda m, k: "client_secret = " + m.s(k, "api_key", m.f._s(HEX, 40)))
    add(A, "JSON 키 값", lambda m, k: E('"apiKey": "') + m.s(k, "api_key", m.f._s(ALNUM, 32)) + E('",'))
    add(A, "헤더 값", lambda m, k: "X-Api-Key: " + m.s(k, "api_key", m.f._s(HEX, 32)))
    add(A, "URL 토큰 파라미터", lambda m, k: E("https://api.acme.io/v1/export?token=") + m.s(k, "token", m.f._s(ALNUM, 32)) + E("&page=2"))
    add(A, "환경변수 시크릿 키", lambda m, k: "JWT_SECRET=" + m.s(k, "api_key", m.f._s(ALNUM + "+/", 40)))

    add(P, "환경변수 할당", lambda m, k: "DB_PASSWORD=" + m.s(k, "password", m.strong()))
    add(P, "무작위 값 할당", lambda m, k: "REDIS_PASSWORD=" + m.s(k, "password", m.rand_pw()))
    add(P, "YAML 쌍점", lambda m, k: "  password: " + m.s(k, "password", m.strong()))
    add(P, "JSON 값", lambda m, k: E('"password": "') + m.s(k, "password", m.strong()) + E('",'))
    add(P, "타입 주석 할당", lambda m, k: E('mailer_password: str = "') + m.s(k, "password", m.strong()) + E('"'))
    add(P, "-p 플래그", lambda m, k: "mysql -u root -p" + m.s(k, "password", m.strong()) + " -h db.internal orders")
    add(P, "계정/값 쌍", lambda m, k: "관리자 페이지 admin / " + m.s(k, "password", m.strong()))
    add(P, "비번 값", lambda m, k: "스테이징 비번 " + m.s(k, "password", m.strong()) + " 입니다")
    add(P, "임시 비밀번호는", lambda m, k: "임시 비밀번호는 " + m.s(k, "password", m.strong()) + " 로 설정했습니다")
    add(P, "SQL IDENTIFIED BY", lambda m, k: E("CREATE USER 'app'@'%' IDENTIFIED BY '") + m.s(k, "password", m.strong()) + E("';"))
    add(P, "채팅 질문 아래의 답", lambda m, k: [("a", "젠킨스 비번 뭐였지?"), ("b", m.s(k, "password", m.r.choice(["panda", "tiger", "maple"]) + str(m.r.randint(1000, 9999))))],
        only="chat")
    add(P, "채팅 줄의 뚜렷한 값", lambda m, k: [("b", "어제 말한 거 " + m.s(k, "password", m.strong()) + " 로 바꿔 놨어요")], only="chat")

    add(D2, "DB_PASSWORD=admin", lambda m, k: "DB_PASSWORD=" + m.s(k, "password", "admin"))
    add(D2, "숫자뿐인 값 할당", lambda m, k: "MYSQL_ROOT_PASSWORD=" + m.s(k, "password", str(m.r.randint(1000, 999999))))
    add(D2, "비번 숫자", lambda m, k: "와이파이 비번 " + m.s(k, "password", str(m.r.randint(1000, 99999999))))
    add(D2, "-p 약한 값", lambda m, k: "mysql -u root -p" + m.s(k, "password", m.r.choice(["admin", "letmein", str(m.r.randint(1000, 999999))])) + " -h prod-db.internal")
    add(D2, "계정/숫자 쌍", lambda m, k: "관리자 페이지 admin / " + m.s(k, "password", str(m.r.randint(1000, 99999999))))
    add("비밀번호 D3", "판별기가 내릴 만한 단어형 값", lambda m, k: "password: " + m.s(k, "password", "mypassword" + str(m.r.randint(10, 99))))
    # 화면 배치로만 알 수 있는 자리 — 관리 화면(admin)에서만
    add(P, "라벨 옆 칸", lambda m, k: ("form", m.r.choice(["Password", "비밀번호", "DB Password"]), m.s(k, "password", m.strong()), "right"), only="admin")
    add(P, "라벨 아래 칸", lambda m, k: ("form", m.r.choice(["Password", "Client Secret", "비밀번호"]), m.s(k, "password", m.strong()), "below"), only="admin")
    add(P, "표 열", lambda m, k: ("table", [m.s(k, "password", m.strong()), m.s(k, "password", m.rand_pw())]), only="admin")
    add(D2, "표 열의 약한 값", lambda m, k: ("table", [m.s(k, "password", m.r.choice(["letmein", "changeit", "admin"])),
                                                  m.s(k, "password", str(m.r.randint(100000, 99999999)))]), only="admin")

    add(N, "postgres URL", lambda m, k: "DATABASE_URL=" + m.s(k, "connection_string", f"postgres://app:{m.rand_pw()}@prod-db.internal:5432/app"))
    add(N, "mongodb URL", lambda m, k: m.s(k, "connection_string", f"mongodb://indexer:{m.strong()}@store-1:27017/tickets"))
    add(N, "mysql 드라이버 URL", lambda m, k: 'engine = create_engine("' + m.s(k, "connection_string", f"mysql+pymysql://svc:{m.rand_pw()}@10.0.3.17:3306/orders") + '")')
    add(N, "https 자격증명 URL", lambda m, k: "git clone " + m.s(k, "connection_string", f"https://deploy:{m.rand_pw()}@git.acme.io/infra/api.git"))
    add(N, "사용자명 없는 redis", lambda m, k: "REDIS_URL=" + m.s(k, "connection_string", f"redis://:{m.rand_pw()}@cache.internal:6379/0"))
    add(N, "JDBC 쿼리 값만", lambda m, k: E("jdbc:mysql://db.internal/app?user=root&password=") + m.s(k, "connection_string", m.strong()))
    add(N, "운영 호스트의 약한 값", lambda m, k: m.s(k, "connection_string", "postgres://root:admin@prod-db.internal:5432/app"))

    add(K, "PEM 블록", lambda m, k: ("pem", k))
    # 정답은 접두어 뒤의 값이다(접두어 `SHA256:`에는 비밀이 없다)
    add("SSH 키 지문", "SHA256 지문", lambda m, k: "The key fingerprint is SHA256:" + m.s(k, "api_key", m.f._s(ALNUM + "+/", 43)))

    G = "안 가리는 것"
    add(G, "XXXX 예시값", lambda m, k: "API_KEY=" + m.d(k, "placeholder", "XXXXXXXXXXXXXXXX"))
    add(G, "${VAR} 템플릿", lambda m, k: "DB_PASSWORD=" + m.d(k, "placeholder", "${DB_PASSWORD}"))
    add(G, "로컬 호스트 예시 URL", lambda m, k: m.d(k, "placeholder", "postgres://user:password@localhost:5432/app"))
    add(G, "커밋 해시", lambda m, k: "commit " + m.d(k, "hash_or_id", m.f._s(HEX, 40)))
    add(G, "docker digest", lambda m, k: "Digest: sha256:" + m.d(k, "hash_or_id", m.f._s(HEX, 64)))
    add(G, "UUID", lambda m, k: "request_id: " + m.d(k, "hash_or_id", m.sc.uuid()))
    add(G, "코드 식", lambda m, k: "token = " + m.d(k, "hash_or_id", "token[:-1]"))
    add(G, "혼자 있는 호스트명", lambda m, k: "배포 대상: " + m.d(k, "hash_or_id", "prod-db-01.internal"))
    add(G, "공유 링크", lambda m, k: "회의록 " + m.d(k, "hash_or_id", "https://docs.google.com/document/d/1" + m.f._s(ALNUM + "-_", 43) + "/edit"))
    return c


FILL_KO = ["점검 내용을 정리하는 중입니다.", "값 반영 뒤 다음 단계로 넘어갑니다.", "배포 전에 한 번 더 확인 부탁드립니다.", "아까 말씀하신 설정입니다.", "넵 확인했습니다"]
FILL_CODE = ["# 운영 설정 (2026-11)", "$ kubectl get pods -n api", "LOG_LEVEL=info", "REGION=ap-northeast-2", "$ cat .env.production", "max_conn = 20"]


def pem_html(sc: Screen, case: str, width: int) -> str:
    start = len(sc.values)
    out = sc.pem("PKCS8", n_lines=4, width=width)
    sc.values[start]["style"] = case
    return out


def term(m: Maker, picked: list[dict], dark: bool, size: int, narrow: bool, numbered: bool) -> tuple[str, int]:
    r = m.r
    lines = [r.choice(FILL_CODE)]
    for c in picked:
        out = c["fn"](m, c["case"])
        lines.append(pem_html(m.sc, c["case"], 64) if isinstance(out, tuple) else out)
        if r.random() < 0.5:
            lines.append(E(r.choice(FILL_CODE + FILL_KO)))
    if numbered:   # IDE 줄 번호 칸
        lines = [f"<span class='sub'>{i + 3} </span>{ln}" if "\n" not in ln else ln for i, ln in enumerate(lines)]
    body = "<pre class='hard' style='margin:0'>" + "\n".join(lines) + "</pre>"
    cols = 52 if narrow else 112
    return page(body, dark, MONO, size), round(size * 0.55 * cols) + 48


def chat(m: Maker, picked: list[dict], dark: bool, size: int) -> tuple[str, int]:
    r = m.r
    msgs: list[tuple[str, str]] = [("a", r.choice(FILL_KO))]
    for c in picked:
        out = c["fn"](m, c["case"])
        if isinstance(out, tuple):
            # 글자색을 따로 준다 — 말풍선의 어두운 글자색을 물려받으면 어두운 테마의 코드 배경 위에서 글자가 안 보인다
            msgs.append(("b", f"<div class='hard code' style='padding:6px;color:{'#d4d4d4' if dark else '#1f2328'}'>"
                              f"{pem_html(m.sc, c['case'], 64)}</div>"))
        elif isinstance(out, list):
            msgs += out
        else:
            msgs.append((r.choice("ab"), out))
        if r.random() < 0.4:
            msgs.append((r.choice("ab"), r.choice(FILL_KO)))
    bg, mine, other = ("#1b1b1b", "#fee500", "#3a3a3c") if dark else ("#b2c7d9", "#fee500", "#ffffff")
    rows = ""
    for who, body in msgs:
        stamp = f"<span class='sub' style='font-size:.75em;align-self:flex-end;margin:0 4px;white-space:nowrap'>오후 {r.randint(1, 11)}:{r.randint(10, 59)}</span>"
        bubble = (f"<div style='max-width:76%;padding:.5em .7em;border-radius:12px;overflow-wrap:anywhere;background:{mine if who == 'b' else other};"
                  f"color:{'#191919' if who == 'b' or not dark else '#eee'}'>{body}</div>")
        rows += (f"<div style='display:flex;justify-content:{'flex-end' if who == 'b' else 'flex-start'};margin:.45em 0'>"
                 + (stamp + bubble if who == "b" else bubble + stamp) + "</div>")
    return page(f"<div style='background:{bg};padding:10px;margin:-14px'>{rows}</div>", dark, SANS, size), round(size * 30) + 40


def admin(m: Maker, picked: list[dict], dark: bool, size: int) -> tuple[str, int]:
    """관리 화면: 라벨-값 폼, 사용자 표, 그 밖의 사례는 설정 줄로. 라벨·머리글과 값의 관계가 좌표에만 있다."""
    r = m.r
    users = ["minsu.kim", "jieun", "svc-deploy", "ops01", "readonly"]
    parts = [f"<h3 style='margin:.2em 0 .6em'>{r.choice(['서비스 설정', 'Account settings', '접속 정보'])}</h3>"]
    for c in picked:
        out = c["fn"](m, c["case"])
        if isinstance(out, tuple) and out[0] == "form":
            _, label, value, where = out
            if where == "right":
                parts.append(f"<table style='margin:.5em 0'><tr><th>Username</th><td>{r.choice(users)}</td></tr>"
                             f"<tr><th>{label}</th><td>{value}</td></tr><tr><th>Role</th><td>{r.choice(['admin', 'viewer', 'editor'])}</td></tr></table>")
            else:
                parts.append(f"<div style='margin:.6em 0'><div class='sub'>{label}</div><div class='code' style='padding:.3em .5em;display:inline-block'>{value}</div></div>")
        elif isinstance(out, tuple) and out[0] == "table":
            rows = "".join(f"<tr><td>{i + 1}</td><td>{r.choice(users)}</td><td>{v}</td><td>{r.choice(['admin', 'viewer', 'editor'])}</td></tr>"
                           for i, v in enumerate(out[1]))
            parts.append(f"<table style='margin:.5em 0'><tr><th>id</th><th>username</th><th>password</th><th>role</th></tr>{rows}</table>")
        elif isinstance(out, tuple):   # PEM
            parts.append(f"<pre class='hard'>{pem_html(m.sc, c['case'], 64)}</pre>")
        else:
            parts.append(f"<div class='code hard' style='margin:.4em 0;padding:.3em .5em'>{out}</div>")
    return page("".join(parts), dark, SANS, size), round(size * 44) + 60


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--seed", type=int, default=31101)
    ap.add_argument("--reps", type=int, default=1, help="(화면 종류 × 테마 × 글자 크기) 칸마다 사례 전체를 몇 번 돌릴지")
    args = ap.parse_args()
    r = random.Random(args.seed)
    f = Fakes(seed=args.seed)
    args.out.mkdir(parents=True, exist_ok=True)
    pool = cases()
    manifest, n = [], 0
    with browser() as b:
        for surface in ("term", "chat", "admin"):
            # 관리 화면에는 배치 사례 전부와, 줄 사례는 여덟 개만(화면 수를 다른 종류의 절반쯤으로)
            mine = [c for c in pool if c["only"] in (None, surface)]
            if surface == "admin":
                mine = [c for c in pool if c["only"] == "admin"] + r.sample([c for c in pool if c["only"] is None], 8)
            for dark in (True, False):
                for size in SIZES:
                    for _ in range(args.reps):
                        order = mine[:]
                        r.shuffle(order)
                        for at in range(0, len(order), PER_SCREEN):
                            sc = Screen(r, f)
                            m = Maker(sc, f, r)
                            picked = order[at:at + PER_SCREEN]
                            narrow = surface == "term" and r.random() < 0.3
                            numbered = surface == "term" and r.random() < 0.3
                            doc, width = (term(m, picked, dark, size, narrow, numbered) if surface == "term"
                                          else chat(m, picked, dark, size) if surface == "chat" else admin(m, picked, dark, size))
                            img, boxes = shoot(b, doc, width, 1)
                            conds = [surface, f"size{size}", "dark" if dark else "light"] + (["narrow"] if narrow else []) + (["numbered"] if numbered else [])
                            name = f"{args.out.name}_{n:04d}"
                            n += 1
                            img.save(args.out / f"{name}.png")
                            ann = {"format": "pixelclean-annotation", "version": 1, "image": {"file": f"{name}.png", "width": img.width, "height": img.height},
                                   "screen_kind": {"term": "terminal", "chat": "chat", "admin": "admin"}[surface], "conditions": conds, "annotator": "ai-generated", "split": "bench",
                                   "boxes": [{"id": f"b{k}", "span_id": bx["span"], "type": bx["type"], "box": [round(v, 1) for v in bx["box"]], "text": bx["text"]}
                                             for k, bx in enumerate(boxes)]}
                            (args.out / f"{name}.json").write_text(json.dumps(ann, ensure_ascii=False), encoding="utf-8")
                            manifest.append({"file": f"{name}.png", "surface": surface, "size": size, "dark": dark, "conditions": conds,
                                             "values": [{"span": v["span"], "type": v["type"], "case": v["style"]} for v in sc.values]})
    (args.out / "manifest.jsonl").write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in manifest) + "\n", encoding="utf-8")
    n_secret = sum(not v["case"].startswith("decoy:") for x in manifest for v in x["values"])
    print(f"{args.out}: 화면 {len(manifest)}장, 가릴 값 {n_secret}개, 가리면 안 되는 값 {sum(len(x['values']) for x in manifest) - n_secret}개")


if __name__ == "__main__":
    main()
