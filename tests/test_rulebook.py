"""룰북 대조 테스트: 탐지 룰북 v3.8.1(docs/RULEBOOK_v3.8.1_detect.pdf — 마스킹 룰북 v3.8.1 + 결정 D1~D4를 표로 합친 것,
2026-12-01에 PIN 행 D5 추가)의 문장마다 사례를 두고, 코드가 그 문장대로 하는지 본다. 탐지 코드를 고쳤는데 여기가 깨지면 룰북을 어긴 것이다 —
룰북을 바꾸기로 정한 것이 아니라면 코드를 되돌린다. 사례 이름의 앞머리가 룰북 표의 행이다.

기대값: mask(가림) · exact(가림 + 범위가 정확히 그 글자) · review(가림 + 확인 필요) · gray(가리지 않음: 회색 또는 표시 없음)
        · share(공유 링크 회색 표시) · none(표시도 없음)
값은 전부 지어낸 것(fakes.py 난수, 시드 고정). 좌표가 필요한 사례는 (글자, x, y) 줄 목록이다.
"""
import pytest

from pixelclean.data.synth.fakes import ALNUM, HEX, Fakes
from pixelclean.detect.pipeline import detect
from pixelclean.schema import AUX_TYPES, Block, TextLine

f = Fakes(381)
PW = "Tiger_49x!"
CASES = []   # (조항, 설명, 입력(문자열 또는 [(글자, x, y)]), 대상 글자, 기대, scope)


def case(clause, note, inp, target, expect, scope="mvp"):
    CASES.append((clause, note, inp, target, expect, scope))


def screen(rows):
    return [Block(lines=[TextLine(text=t, box=(x, y, 9.0 * len(t), 16.0))]) for t, x, y in rows]


# ---- API 키 · 토큰 ----
A = "API 키·토큰"
for name, key, line in [("AWS", f.aws_access_key(), "AWS_ACCESS_KEY_ID={}"), ("GitHub", f.github_pat(), "git clone https://{}@github.com/acme/api.git"),
                        ("Slack", f.slack_token(), "SLACK_BOT_TOKEN={}"), ("Stripe", f.stripe_key(), "stripe.api_key = \"{}\""),
                        ("Google", f.google_api_key(), "GOOGLE_API_KEY={}"), ("OpenAI", "sk-proj-" + f._s(ALNUM, 48), "OPENAI_API_KEY={}")]:
    case(A, f"공급자 키 {name}", line.format(key), key, "mask")
jwt = f.jwt()
case(A, "JWT", f"Authorization: Bearer {jwt}", jwt, "mask")
bt = f.bearer_token()
case(A, "Bearer 토큰", f"curl -H 'Authorization: Bearer {bt}' https://api.acme.io/v1/me", bt, "mask")
tok = f._s(ALNUM, 32)
case(A, "URL 속 ?token= (값만)", f"https://api.acme.io/v1/export?token={tok}&page=2", tok, "exact")
case(A, "키 이름 뒤의 값", f'"apiKey": "{tok}"', tok, "exact")
hx = f._s(HEX, 40)
case(A, "해시처럼 생겨도 시크릿 키 이름 뒤면 가림", f"client_secret = {hx}", hx, "mask")
sk = f.stripe_key()
case(A, "OCR이 `_`를 공백으로", sk.replace("sk_live_", "sk_live ", 1), sk[len("sk_live_"):], "mask")
gh = f.github_pat()
case(A, "OCR이 `_`를 점으로", "token: " + gh.replace("ghp_", "ghp.", 1), gh[4:], "mask")

# ---- 비밀번호 ----
P = "비밀번호"
case(P, "PW=값 (값만)", f"PW={PW}", PW, "exact")
case(P, "-p값", f"mysql -u root -p{PW} -h db.internal", PW, "exact")
case(P, "-p 값", f"mysql -u root -p {PW} orders", PW, "exact")
case(P, "admin/값", f"관리자 페이지 admin/{PW}", PW, "exact")
case(P, "비번 값", f"스테이징 비번 {PW} 입니다", PW, "exact")
case(P, "라벨 옆 칸", [("Password", 0, 0), (PW, 300, 0)], PW, "mask")
case(P, "라벨 아래 칸", [("Password", 0, 0), (PW, 0, 24)], PW, "mask")
case(P, "표 열", [("id username password role", 0, 0), ("1 minsu.kim", 0, 24), (PW, 108, 24), ("admin", 198, 24)], PW, "mask")
case(P, "쿼리 ?password=", f"https://intra.acme.io/login?user=ops&password={PW}", PW, "mask")
case(P, "SQL IDENTIFIED BY", f"CREATE USER 'app'@'%' IDENTIFIED BY '{PW}';", PW, "mask")
case(P, ".pgpass", f"db.internal:5432:app:svc:{PW}", PW, "mask")
case(P + " D2", "호스트 없는 약한 값 DB_PASSWORD=admin", "DB_PASSWORD=admin", "admin", "mask")
case(P + " D2", "호스트 없는 약한 값 DB_PASSWORD=1234", "DB_PASSWORD=1234", "1234", "mask")
case(P + " D2", "코드의 password = username 은 아님", "password = username", "username", "gray")
case(P + " D2", "약한 값 × 자리: 비번 1234", "스테이징 비번 1234", "1234", "mask")
case(P + " D2", "약한 값 × 자리: -padmin", "mysql -u root -padmin -h prod-db.internal", "admin", "mask")
case(P + " D2", "약한 값 × 자리: admin / 8882", "관리자 페이지 admin / 8882", "8882", "mask")
case(P + " D3", "판별기가 내려도 가리고 확인 필요", "password: mypassword99", "mypassword99", "review")
case(P + " D3", "템플릿은 회색 그대로", "password: ${DB_PASSWORD}", "${DB_PASSWORD}", "gray")

# ---- 비밀번호 (채팅) ----
C = "비밀번호(채팅)"
case(C, "대화 줄의 뚜렷한 비밀번호 모양 (키워드 없음)", [("어제 말한 거 Zebra_8214!x 로 바꿔 놨어요", 40, 0), ("넵 확인했습니다", 500, 40)], "Zebra_8214!x", "mask")
case(C, "질문 아래의 소문자+숫자 값", [("젠킨스 비번 뭐였지?", 40, 0), ("panda7137", 500, 40)], "panda7137", "mask")
case(C, "질문이 없으면 소문자+숫자 값은 아님", [("점심 뭐 먹을까요", 40, 0), ("panda7137", 500, 40)], "panda7137", "gray")
case(C, "아이디 언급 줄은 제외", [("젠킨스 아이디 뭐였지?", 40, 0), ("panda7137", 500, 40)], "panda7137", "gray")
case(C, "레포 언급 줄은 제외", [("그 레포 이름 뭐였지?", 40, 0), ("panda7137", 500, 40)], "panda7137", "gray")

# ---- 접속 문자열 ----
N = "접속 문자열 D1"
for url in ["postgres://app:Qw8!xT9z@prod-db:5432/app", "https://admin:Qw8!xT9z@jenkins.acme.io/job", "ftp://uploader:Qw8!xT9z@files.acme.io/in",
            "redis://:Qw8!xT9z@cache:6379"]:
    case(N, "자격증명 URL 전체 " + url.split(":")[0], f"접속은 {url} 로", url, "exact")
case(N, "값이 자격증명 URL이면 URL 규칙 우선", "DATABASE_URL=postgres://app:Qw8!xT9z@prod-db:5432/app", "postgres://app:Qw8!xT9z@prod-db:5432/app", "exact")
case(N, "JDBC 쿼리는 값만", "jdbc:mysql://db/app?user=root&password=Qw8!xT9z", "Qw8!xT9z", "exact")
case(N, "ADO.NET은 값만", "Server=db;User Id=sa;Password=Qw8!xT9z;", "Qw8!xT9z", "exact")
case(N, "혼자 있는 호스트명은 안 가림", "배포 대상: prod-db-01.internal", "prod-db-01.internal", "gray")
D2 = "접속 문자열 D2"
for url, exp in [("postgres://user:<password>@prod-db", "gray"), ("postgres://user:password@localhost", "gray"),
                 ("postgres://user:password@db.example.com", "gray"), ("postgres://user:password@host:5432/db", "gray"),
                 ("postgres://root:admin@prod-db.internal", "mask"), ("mysql://root:changeme@10.0.3.12/app", "mask"),
                 ("postgres://postgres:postgres@db:5432", "mask"), ("postgres://user:password@db.test", "mask")]:
    case(D2, ("예시값 " if exp == "gray" else "가림 ") + url.split("@")[1], url, url, exp)

# ---- 개인 키 · SSH 지문 ----
K = "개인 키"
body = f.private_key_lines(3)[1:-1] if f.private_key_lines(3)[0].startswith("-") else f.private_key_lines(3)
pem = "-----BEGIN PRIVATE KEY-----\n" + "\n".join(body) + "\n-----END PRIVATE KEY-----"
case(K, "본문은 가림", pem, body[0], "mask")
case(K, "머리줄은 안 가림", pem, "-----BEGIN PRIVATE KEY-----", "gray")
case(K, "꼬리줄은 안 가림", pem, "-----END PRIVATE KEY-----", "gray")
fp = "SHA256:" + f._s(ALNUM + "+/", 43)
case("SSH 키 지문", "SHA256: 지문은 가림", f"The key fingerprint is {fp} deploy@build-02", fp[7:], "mask")

# ---- 안 가리는 것 ----
G = "안 가리는 것"
for line, tgt in [("API_KEY=XXXXXXXXXXXXXXXX", "XXXXXXXXXXXXXXXX"), ("password: ********", "********"), ("TOKEN=<TOKEN>", "<TOKEN>"),
                  ("PASSWORD=${VAR}", "${VAR}"), ("password: {{ vault_pw }}", "{{ vault_pw }}"), ("PASSWORD=%DB_PW%", "%DB_PW%")]:
    case(G, "예시값 " + tgt[:10], line, tgt, "gray")
v = f._s(ALNUM, 32)
case(G, "예시 키 API_KEY_SAMPLE", f"API_KEY_SAMPLE={v}", v, "gray")
case(G, "예시 키 example_key", f"example_key: {v}", v, "gray")
case(G, "코드 식 token[:-1]", "token = token[:-1]", "token[:-1]", "gray")
case(G, "코드 식 n.lower()", "key = n.lower()", "n.lower()", "gray")
case(G, "코드 식 self.x", "password = self.password", "self.password", "gray")
case(G, "해시 sha256: (docker digest)", "image: api@sha256:" + f._s(HEX, 64), "sha256:", "gray")
dg = f._s(HEX, 64)
case(G, "해시 sha256: 값", f"Digest: sha256:{dg}", dg, "gray")
b88 = f._s(ALNUM + "+/", 86) + "=="
case(G, "해시 sha512- (npm integrity)", f'"integrity": "sha512-{b88}"', b88, "gray")
h1 = f._s(ALNUM + "+/", 43) + "="
case(G, "해시 h1: (go.sum)", f"github.com/acme/kit v1.4.2 h1:{h1}", h1, "gray")
ch = f._s(HEX, 40)
case(G, "커밋 해시", f"commit {ch}", ch, "gray")
uid = f"{f._s(HEX, 8)}-{f._s(HEX, 4)}-4{f._s(HEX, 3)}-a{f._s(HEX, 3)}-{f._s(HEX, 12)}"
case(G, "UUID", f"request_id: {uid}", uid, "gray")
case(G, "k8s 파드명", "api-7d9f8b6c5d-x2kqp   1/1   Running   0   3d", "api-7d9f8b6c5d-x2kqp", "gray")
doc = "https://docs.google.com/document/d/" + f._s(ALNUM + "-_", 44) + "/edit"
case(G + " D4", "공유 링크는 회색 + 근거", f"회의록 {doc} 참고", doc, "share")
st = f._s(ALNUM, 40)
case(G + " D4", "공유 링크 속 토큰 파라미터는 가림", f"{doc}?usp=sharing&token={st}", st, "mask")

# ---- PIN (D5, 2026-12-01 추가 — docs/DECISIONS_2026-12-01.md) ----
N = "PIN D5"
case(N, "디버거 PIN (묶음)", "* Debugger PIN: 482-913-207", "482-913-207", "exact")
case(N, "--pin 플래그", "softhsm2-util --init-token --slot 0 --pin 5172 --so-pin 9364", "5172", "exact")
case(N, "--so-pin 플래그", "softhsm2-util --init-token --slot 0 --pin 5172 --so-pin 9364", "9364", "exact")
case(N, "한글 문장 속 PIN", "배포 승인 PIN 381946 입니다", "381946", "exact")
case(N, "GPIO 핀 번호는 아님", "LED_PIN = 13", "13", "gray")
case(N, "pinMode 호출은 아님", "pinMode(7, OUTPUT);", "7", "gray")
case(N, "버전 고정 문장은 아님", "pin the version to 2024 before the release", "2024", "gray")

# ---- 개인정보 범위 ----
S = "개인정보 범위"
pii = "연락처 010-2345-6789, 메일 kim.dev@acme.co.kr"
case(S, "MVP 범위에서는 전화번호를 내지 않음", pii, "010-2345-6789", "none")
case(S, "MVP 범위에서는 이메일을 내지 않음", pii, "kim.dev@acme.co.kr", "none")
case(S, "범위 all이면 전화번호 가림", pii, "010-2345-6789", "mask", "all")
case(S, "범위 all이면 이메일 가림", pii, "kim.dev@acme.co.kr", "mask", "all")
case(S, "더미 전화번호는 회색", "문의 010-1234-5678", "010-1234-5678", "gray", "all")
case(S, "더미 이메일은 회색", "메일 user@example.com", "user@example.com", "gray", "all")


def verdict(inp, target, scope):
    blocks = screen(inp) if isinstance(inp, list) else [inp]
    texts = [b if isinstance(b, str) else b.text for b in blocks]
    bi = next(i for i, t in enumerate(texts) if target in t)
    a = texts[bi].find(target)
    b = a + len(target)
    spans = [s for s in detect(blocks, mode="full", scope=scope) if s.block == bi and s.start < b and s.end > a]
    masks = [s for s in spans if s.type not in AUX_TYPES]
    covered = sum(any(s.start <= i < s.end for s in masks) for i in range(a, b)) / len(target)
    if masks and covered >= 0.999:
        exact = len(masks) == 1 and (masks[0].start, masks[0].end) == (a, b)
        review = any(s.reason == "needs_review" for s in masks)
        got = "review" if review else ("exact" if exact else "mask")
    elif masks:
        got = f"partial({covered:.0%})"
    elif any(s.reason == "share_link" for s in spans):
        got = "share"
    elif spans:
        got = "gray"
    else:
        got = "none"
    detail = ", ".join(f"{s.type}/{s.rule_id}" for s in spans)   # 실패 메시지용: 어떤 규칙이 무엇으로 냈나
    return got, detail


OK = {"mask": {"mask", "exact", "review"}, "exact": {"exact"}, "review": {"review"}, "gray": {"gray", "none", "share"},
      "share": {"share"}, "none": {"none"}}


# 룰북 문장인데 지금 판이 못 지키는 사례 — 풀 문제의 번호(docs/PLAN_v3.12.md). 고치면 여기서 지운다(strict라서 통과하면 실패로 알려 준다)
KNOWN_GAPS: dict[str, str] = {}   # P4에서 세 사례(약한 값 × 자리)가 통과해 비었다
PARAMS = [pytest.param(*c, id=f"{c[0]} | {c[1]}",
                       marks=[pytest.mark.xfail(strict=True, reason=f"풀 문제 {KNOWN_GAPS[c[1]]}")] if c[1] in KNOWN_GAPS else [])
          for c in CASES]


@pytest.mark.parametrize("clause,note,inp,target,expect,scope", PARAMS)
def test_rulebook_row(clause, note, inp, target, expect, scope):
    got, detail = verdict(inp, target, scope)
    assert got in OK[expect], f"{clause} — {note}: 기대 {expect}, 실제 {got} ({detail})"
