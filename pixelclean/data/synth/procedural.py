"""합성 생성기 v3 (절차적): 템플릿 22개를 외우던 v1(`templates.py`)과 달리 키 이름·표기법·값 형식·문맥을 조합으로 뽑는다.

Stage 2(후보 진위 판별) 학습용이다. 한 샘플 = 블록 하나의 텍스트 + 정답 스팬. 2차원 자리(라벨 위·표 열·앞 말풍선)
후보는 판별기 면제 경로라 여기서 만들지 않는다.

- 값: 비밀번호 스타일 8종, 공급자형 키·토큰, URL·JDBC·ADO.NET 접속 문자열, PEM. 전부 Fakes 난수 — 실제 키는 없다.
- 음성: 플레이스홀더·환경변수 참조·코드 식·불리언, 해시류(커밋·sha256·npm integrity·go.sum h1·docker digest·UUID·ETag),
  버전·경로·URL·포트 같은 일반 값. 같은 키 이름 뒤에도 음성 값이 오게 해서 "키워드만 보고 통과"를 못 하게 한다.
- 실화면 평가셋(evalset, 평가 전용) 시나리오 코드와는 독립적으로 썼다. 평가셋 생성기를 보고 만들지 않았다.
- split="holdout"은 키 이름 어휘·표기법 일부를 학습에서 빼 둔 조합만 써서 "처음 보는 문맥" 일반화를 잰다.
"""
from __future__ import annotations

import base64
import json
import random
import string
from dataclasses import dataclass, field

from pixelclean.data.synth.fakes import Fakes

ALNUM = string.ascii_letters + string.digits
HEX = "0123456789abcdef"
B64 = ALNUM + "+/"
B64URL = ALNUM + "-_"

SECRET = ("api_key", "token", "password", "connection_string", "private_key")


@dataclass
class ProcSample:
    text: str
    spans: list[tuple[int, int, str]] = field(default_factory=list)   # (start, end, type) — type은 15클래스 id
    kind: str = ""         # 표기법 이름 (분석용)


# ---------------------------------------------------------------------------------------------------------------
# 값 생성
# ---------------------------------------------------------------------------------------------------------------
_WORDS = ("summer", "winter", "dragon", "coffee", "seoul", "tiger", "bluesky", "master", "korea", "hello", "busan",
          "sunshine", "monkey", "shadow", "orange", "pepper", "galaxy", "rocket", "forest", "silver", "harbor", "maple",
          "jeju", "hangang", "sejong", "daegu", "incheon", "kimchi", "bibim", "nabi", "haneul", "baram", "sarang",
          "falcon", "zebra", "puma", "lemon", "mango", "violet", "cosmos", "nova", "atlas", "delta", "omega")
_KO_TYPED = ("gksrmf", "dkssud", "tkfkd", "rlaehdgns", "qkqh", "dlstjd", "wjdtn", "rhkdwls", "akstp", "tjdnf")
_KEYBOARD = ("qwer", "asdf", "zxcv", "1q2w3e4r", "qwerty", "1qaz2wsx", "q1w2e3r4", "!qaz@wsx")
_SYMS = "!@#$%^&*_-+=?."


class Values:
    def __init__(self, f: Fakes):
        self.f = f
        self.r = f.r

    def _s(self, alphabet: str, n: int) -> str:
        return "".join(self.r.choice(alphabet) for _ in range(n))

    # ---- 비밀번호 ----
    def password(self) -> str:
        r = self.r
        style = r.choices(range(8), weights=(4, 2, 2, 1, 1, 2, 1, 1))[0]
        if style == 0:      # 사전어 + 숫자 + 기호 (가장 흔함)
            w = r.choice(_WORDS)
            w = w.capitalize() if r.random() < 0.5 else (w.upper() if r.random() < 0.1 else w)
            return f"{w}{r.choice(('', '_', '@', '.', '#', '-'))}{r.randint(0, 9999)}{r.choice(('', '!', '!!', '#', '$', '*', '@', '^'))}"
        if style == 1:      # 무작위 강한 값
            n = r.randint(10, 24)
            s = list(self._s(ALNUM, n - 2) + r.choice(_SYMS) + r.choice(string.digits))
            r.shuffle(s)
            return "".join(s)
        if style == 2:      # leet
            w = r.choice(("Password", "Admin", "Welcome", "Letmein", "Secret", "Master", "Dragon", "Summer"))
            w = w.replace("a", "@").replace("o", "0").replace("e", "3") if r.random() < 0.7 else w.replace("s", "$")
            return f"{w}{r.randint(1, 2030)}{r.choice(('!', '#', '', '!!'))}"
        if style == 3:      # 패스프레이즈
            k = r.randint(3, 4)
            sep = r.choice(("-", "_", ".", ""))
            ws = [r.choice(_WORDS) for _ in range(k)]
            if not sep:
                ws = [w.capitalize() for w in ws]
            return sep.join(ws) + (str(r.randint(1, 99)) if r.random() < 0.7 else "")
        if style == 4:      # 자판 패턴
            return f"{r.choice(_KEYBOARD)}{r.choice(('', '!', '@', '!@#', '1234', '12#'))}{r.randint(0, 99) if r.random() < 0.5 else ''}"
        if style == 5:      # 한글 자판으로 친 영문
            w = r.choice(_KO_TYPED)
            return f"{w}{r.randint(1, 9999)}{r.choice(('!', '!!', '@', '#', '*', ''))}"
        if style == 6:      # 이름 + 생일
            name = self.f.en.first_name().lower()
            name = name.capitalize() if r.random() < 0.5 else name
            return f"{name}{r.randint(1970, 2010)}{r.choice(('!', '', '#', '0' + str(r.randint(1, 9))))}"
        # 대소문자 섞인 단어 둘 + 숫자
        return f"{r.choice(_WORDS).capitalize()}{r.choice(_WORDS).capitalize()}{r.randint(10, 999)}{r.choice(_SYMS)}"

    # ---- API 키 ----
    def api_key(self) -> str:
        r = self.r
        k = r.randrange(16)
        if k == 0:
            return "AKIA" + self._s(string.ascii_uppercase + "234567", 16)
        if k == 1:
            return self._s(B64, 40)                                       # AWS secret
        if k == 2:
            return r.choice(("sk_live_", "rk_live_", "pk_live_")) + self._s(ALNUM, r.choice((24, 32, 99)))
        if k == 3:
            return "AIza" + self._s(B64URL, 35)
        if k == 4:
            return "sk-" + r.choice(("proj-", "", "svcacct-")) + self._s(B64URL, r.choice((48, 64, 80)))
        if k == 5:
            return "sk-ant-api03-" + self._s(B64URL, 80)
        if k == 6:
            return "SG." + self._s(B64URL, 22) + "." + self._s(B64URL, 43)
        if k == 7:
            return "SK" + self._s(HEX, 32)                                # twilio
        if k == 8:
            return "key-" + self._s(HEX, 32)                              # mailgun
        if k == 9:
            return self._s(B64, 86) + "=="                                # azure storage
        if k == 10:
            return self._s(HEX, r.choice((32, 40, 64)))
        if k == 11:
            return self._s(ALNUM, r.randint(20, 48))
        if k == 12:
            return "npm_" + self._s(ALNUM, 36)
        if k == 13:
            return self._s(string.ascii_uppercase + string.digits, r.choice((20, 32)))
        if k == 14:
            return f"{self._s(HEX, 8)}-{self._s(HEX, 4)}-{self._s(HEX, 4)}-{self._s(HEX, 4)}-{self._s(HEX, 12)}"  # heroku형 UUID 키
        return "AC" + self._s(HEX, 32)

    # ---- 토큰 ----
    def token(self) -> str:
        r = self.r
        k = r.randrange(10)
        if k <= 1:
            return self.f.jwt()
        if k == 2:
            return r.choice(("ghp_", "gho_", "ghs_", "ghu_")) + self._s(ALNUM, 36)
        if k == 3:
            return "github_pat_" + self._s(ALNUM, 22) + "_" + self._s(ALNUM, 59)
        if k == 4:
            return f"xox{r.choice('bpae')}-{self._s(string.digits, 12)}-{self._s(string.digits, 13)}-{self._s(ALNUM, 24)}"
        if k == 5:
            return "glpat-" + self._s(B64URL, 20)
        if k == 6:   # discord 형
            return f"{self._s(B64URL, 24)}.{self._s(B64URL, 6)}.{self._s(B64URL, 27)}"
        if k == 7:
            return self._s(B64URL, r.randint(32, 64))
        if k == 8:
            return "ya29." + self._s(B64URL, r.randint(60, 120))
        return self._s(HEX, 64)

    # ---- 접속 문자열: (전체 문자열, 정답 구간들(상대 오프셋)) ----
    def connection(self) -> tuple[str, list[tuple[int, int]]]:
        r = self.r
        user = r.choice((self.f.en.user_name(), "admin", "root", "app", "svc_" + r.choice(_WORDS), "postgres", "deploy"))
        pw = self.password()
        host = r.choice(("db.internal", "10.0.3.17", "prod-db.cluster.local", "cache.svc", "mysql-0.mysql",
                         f"{r.choice(_WORDS)}-db.{r.choice(('corp', 'prod', 'stage'))}.local",
                         f"{r.choice(_WORDS)}.c{self._s(HEX, 6)}.ap-northeast-2.rds.amazonaws.com"))
        db = r.choice(("app", "prod", "users", "orders", "main", "analytics"))
        k = r.randrange(10)
        if k <= 5:
            scheme, port = r.choice((("postgresql", 5432), ("postgres", 5432), ("mysql", 3306), ("mariadb", 3306),
                                     ("mongodb", 27017), ("mongodb+srv", None), ("redis", 6379), ("rediss", 6380),
                                     ("amqp", 5672), ("amqps", 5671), ("mssql", 1433)))
            hp = host if port is None else f"{host}:{port}"
            s = f"{scheme}://{user}:{pw}@{hp}/{db}"
            if r.random() < 0.3:
                s += r.choice(("?sslmode=require", "?retryWrites=true&w=majority", "?charset=utf8mb4", "?ssl=true"))
            return s, [(0, len(s))]
        if k <= 7:   # JDBC — 팀 결정(2026-10-25): 정답은 비밀번호 값만
            sub = r.choice(("mysql", "postgresql", "mariadb", "sqlserver", "oracle:thin"))
            if sub == "sqlserver":
                pre = f"jdbc:sqlserver://{host}:1433;databaseName={db};user={user};password="
                s = pre + pw + ";encrypt=true"
            else:
                pre = f"jdbc:{sub}://{host}:3306/{db}?user={user}&password="
                s = pre + pw + r.choice(("", "&useSSL=true", "&serverTimezone=UTC"))
            return s, [(len(pre), len(pre) + len(pw))]
        # ADO.NET / ODBC
        kw = r.choice((("Server", "Database", "User Id", "Password"), ("Data Source", "Initial Catalog", "User ID", "Password"),
                       ("Host", "Database", "Username", "Password"), ("Server", "Database", "Uid", "Pwd")))
        pre = f"{kw[0]}={host};{kw[1]}={db};{kw[2]}={user};{kw[3]}="
        s = pre + pw + r.choice((";", ";Encrypt=True;", ";TrustServerCertificate=true;", ""))
        return s, [(len(pre), len(pre) + len(pw))]

    # ---- 음성 값 ----
    def placeholder(self, key: str = "API_KEY") -> str:
        r = self.r
        up = key.upper().replace("-", "_").replace(".", "_")
        return r.choice((
            "your-api-key-here", "<YOUR_TOKEN>", "changeme", "xxxxxxxxxxxxxxxx", f"${{{up}}}", f"${up}",
            f"{{{{ secrets.{up} }}}}", f"%{up}%", "********", "REDACTED", "<redacted>", "INSERT_KEY_HERE", "example-token",
            "sk_test_XXXXXXXXXXXXXXXX", "your_password", "<password>", "<비밀번호>", "TODO", "dummy", "secret",
            "password", "test1234", "example", "replace-me", "<insert-secret>", "...", "null", "None", "''", '""',
            f"os.environ[\"{up}\"]", f"process.env.{up}", f"getenv(\"{up}\")", f"!Ref {up.title().replace('_', '')}",
            f"vault:secret/data/app#{key.lower()}", f"env({up})", "${{ secrets." + up + " }}", "{{ .Values." + key + " }}"))

    def code_expr(self, key: str = "password") -> str:
        r = self.r
        k = key.split(".")[-1].lower()
        return r.choice((f"self.{k}", f"config.get(\"{k}\")", f"request.form[\"{k}\"]", f"hash_{k}({k})",
                         f"settings.{k.upper()}", f"cfg.{k}", f"args.{k}", f"opts.{k}", f"user.{k}_hash",
                         f"bcrypt.hashpw({k}, salt)", f"{k}.encode()", f"new_{k}", f"get_{k}()", f"this.{k}",
                         "true", "false", "True", "False", "required", "optional", "str", "string", "Optional[str]",
                         "len(password) < 8", f"input('{k}: ')", "getpass()", "ENV_VAR"))

    def hash_like(self) -> tuple[str, str]:
        """(값, 앞에 붙을 맥락 단어) — 해시·ID류. 문맥 단어가 있어야 사람이 해시로 안다."""
        r = self.r
        k = r.randrange(12)
        if k == 0:
            return self._s(HEX, 40), r.choice(("commit", "sha", "HEAD is now at", "Merge", "revision"))
        if k == 1:
            return self._s(HEX, 7), r.choice(("commit", "*", "fix:", "pick"))
        if k == 2:
            return "sha256:" + self._s(HEX, 64), r.choice(("digest:", "Digest:", "image@", "sha256"))
        if k == 3:
            return "sha512-" + self._s(B64, 86) + "==", "integrity"
        if k == 4:
            return "sha1-" + self._s(B64, 27) + "=", "integrity"
        if k == 5:
            return "h1:" + self._s(B64, 43) + "=", r.choice(("v1.2.3", "v0.9.1/go.mod", "v2.0.0"))
        if k == 6:
            return str(self.f.r.getrandbits(128).to_bytes(16, "big").hex()), r.choice(("md5", "checksum", "ETag:", "etag"))
        if k == 7:
            u = self._s(HEX, 8) + "-" + self._s(HEX, 4) + "-4" + self._s(HEX, 3) + "-a" + self._s(HEX, 3) + "-" + self._s(HEX, 12)
            return u, r.choice(("request_id", "trace_id", "id:", "uuid", "X-Request-Id:", "correlationId"))
        if k == 8:
            return self._s(HEX, 64), r.choice(("sha256sum", "SHA256", "checksum", "hash:", "fingerprint"))
        if k == 9:
            return self._s(ALNUM, 22), r.choice(("run_id", "build", "job", "object id", "message-id"))
        if k == 10:
            return "W/\"" + self._s(HEX, 16) + "\"", "ETag:"
        return self._s(HEX, 12), r.choice(("container", "CONTAINER ID", "pod", "image id"))

    def plain_value(self) -> str:
        r = self.r
        return r.choice((
            f"{r.randint(1, 65535)}", f"v{r.randint(0, 9)}.{r.randint(0, 30)}.{r.randint(0, 99)}", "true", "false",
            f"https://{r.choice(_WORDS)}.example.com/api/v{r.randint(1, 3)}", f"/var/lib/{r.choice(_WORDS)}/data",
            f"{r.choice(_WORDS)}-service", f"{r.randint(1, 255)}.{r.randint(0, 255)}.{r.randint(0, 255)}.{r.randint(1, 254)}",
            "us-east-1", "ap-northeast-2", "info", "debug", f"{r.randint(1, 120)}s", "utf-8", "Asia/Seoul",
            f"{r.choice(_WORDS)}@{r.choice(('example.com', 'corp.local'))}", f"{r.choice(_WORDS)}_{r.choice(_WORDS)}",
            f"{r.randint(2020, 2026)}-{r.randint(1, 12):02d}-{r.randint(1, 28):02d}", "production", "localhost:8080",
            f"{r.choice(_WORDS)}.{r.choice(('png', 'json', 'yaml', 'log'))}", "HS256", "RS256", "bcrypt", "AES-256-GCM"))


# 코드 식별자 음성(2026-10-27 v3.1): 엔트로피 규칙이 16자 이상 식별자를 키로 올린다. 일반 프로그래밍 단어로 조합한다.
_CODE_WORDS = ("get", "set", "load", "save", "parse", "build", "create", "update", "delete", "fetch", "handle", "process",
               "convert", "validate", "compute", "apply", "render", "train", "predict", "encode", "decode", "init", "reset",
               "user", "account", "session", "request", "response", "config", "settings", "model", "layer", "tensor",
               "buffer", "cache", "index", "query", "result", "value", "handler", "manager", "service", "client",
               "server", "worker", "task", "event", "message", "stream", "file", "path", "image", "frame", "batch",
               "feature", "vector", "matrix", "weight", "bias", "norm", "attention", "embedding", "output", "input",
               "default", "global", "local", "max", "min", "total", "count", "size", "length", "width", "height",
               "test", "mock", "fixture", "helper", "util", "parser", "lexer", "token", "node", "tree", "graph",
               "schema", "field", "column", "table", "record", "entry", "item", "group", "filter", "sort", "order",
               "deprecated", "legacy", "experimental", "internal", "public", "private", "async", "callback", "wrapper")


def code_identifier(r: random.Random) -> str:
    k = r.randrange(6)
    n = r.randint(2, 4)
    words = [r.choice(_CODE_WORDS) for _ in range(n)]
    suffix = r.choice(("", "", str(r.randint(0, 99)), f"v{r.randint(1, 5)}", f"{r.randint(2, 64)}"))
    if k == 0:
        return "_".join(words) + (("_" if r.random() < 0.5 else "") + suffix if suffix else "")
    if k == 1:
        return "".join(w.capitalize() for w in words) + suffix
    if k == 2:
        return words[0] + "".join(w.capitalize() for w in words[1:]) + suffix
    if k == 3:
        return "_".join(w.upper() for w in words) + ("_" + suffix if suffix else "")
    if k == 4:
        return ".".join(words[:2]) + "." + "".join(w.capitalize() for w in words[2:] or ["Obj"]) + suffix
    return "test_" + "_".join(words) + suffix


# ---------------------------------------------------------------------------------------------------------------
# 키 이름
# ---------------------------------------------------------------------------------------------------------------
_SCOPES = ("", "", "", "PROD", "DEV", "STAGING", "APP", "SERVICE", "LOCAL", "TEST", "INTERNAL", "PUBLIC", "BACKUP")
_SERVICES = ("", "", "DB", "DATABASE", "POSTGRES", "MYSQL", "REDIS", "MONGO", "SMTP", "MAIL", "ADMIN", "ROOT", "AWS",
             "GCP", "AZURE", "STRIPE", "GITHUB", "GITLAB", "SLACK", "TWILIO", "SENDGRID", "OPENAI", "JWT", "OAUTH",
             "CLIENT", "API", "S3", "KAFKA", "RABBITMQ", "ELASTIC", "SENTRY", "DATADOG", "NAVER", "KAKAO", "TOSS",
             "FIREBASE", "SUPABASE", "LDAP", "VAULT", "DOCKER", "NPM", "REGISTRY", "WEBHOOK", "SESSION", "COOKIE")
# (명사, 타입). holdout에서만 쓰는 명사를 따로 둔다 — 학습에 없던 키 이름에도 버티는지 잰다.
_NOUNS = (("PASSWORD", "password"), ("PASS", "password"), ("PWD", "password"), ("PASSWD", "password"),
          ("SECRET", "api_key"), ("SECRET_KEY", "api_key"), ("API_KEY", "api_key"), ("APIKEY", "api_key"),
          ("ACCESS_KEY", "api_key"), ("PRIVATE_KEY", "api_key"), ("CLIENT_SECRET", "api_key"), ("KEY", "api_key"),
          ("TOKEN", "token"), ("ACCESS_TOKEN", "token"), ("AUTH_TOKEN", "token"), ("BEARER_TOKEN", "token"),
          ("REFRESH_TOKEN", "token"), ("API_TOKEN", "token"), ("SIGNING_KEY", "api_key"), ("MASTER_KEY", "api_key"))
_HOLDOUT_NOUNS = (("CREDENTIAL", "api_key"), ("PASSPHRASE", "password"), ("SESSION_TOKEN", "token"),
                  ("ENCRYPTION_KEY", "api_key"), ("SECRET_ACCESS_KEY", "api_key"), ("ID_TOKEN", "token"),
                  ("USER_PASSWORD", "password"), ("APP_SECRET", "api_key"))
_NEUTRAL_NOUNS = ("HOST", "PORT", "USER", "USERNAME", "URL", "REGION", "TIMEOUT", "NAME", "ID", "CLIENT_ID",
                  "BUCKET", "ENDPOINT", "LOG_LEVEL", "VERSION", "ENV", "DEBUG", "MAX_RETRIES", "CHANNEL", "EMAIL")


def _case(r: random.Random, parts: list[str]) -> str:
    parts = [p for p in parts if p]
    words = [w for p in parts for w in p.split("_")]
    style = r.choices(("UPPER", "snake", "camel", "Pascal", "kebab", "dot"), weights=(5, 3, 3, 1, 1, 1))[0]
    if style == "UPPER":
        return "_".join(w.upper() for w in words)
    if style == "snake":
        return "_".join(w.lower() for w in words)
    if style == "camel":
        return words[0].lower() + "".join(w.capitalize() for w in words[1:])
    if style == "Pascal":
        return "".join(w.capitalize() for w in words)
    if style == "kebab":
        return "-".join(w.lower() for w in words)
    return ".".join(w.lower() for w in words)


def key_name(r: random.Random, split: str) -> tuple[str, str]:
    nouns = _HOLDOUT_NOUNS if split == "holdout" else _NOUNS
    noun, typ = r.choice(nouns)
    return _case(r, [r.choice(_SCOPES), r.choice(_SERVICES), noun]), typ


def neutral_key(r: random.Random) -> str:
    return _case(r, [r.choice(_SCOPES), r.choice(_SERVICES), r.choice(_NEUTRAL_NOUNS)])


# ---------------------------------------------------------------------------------------------------------------
# 표기법: (키, 값) → 한 줄. 값의 위치를 돌려준다.
# ---------------------------------------------------------------------------------------------------------------
_NOTATIONS_TRAIN = ("env", "export", "yaml", "json", "toml", "py", "js", "go", "cs", "java", "php", "xml_tag",
                    "xml_attr", "cli_long", "cli_eq", "docker_e", "header", "url_param", "log_kv", "label", "ps_env",
                    "properties", "ini_space", "set_win")
_NOTATIONS_HOLDOUT = ("rb", "kt", "helm_set", "hcl", "tf_var", "dotted_yaml")


def notation_line(r: random.Random, note: str, key: str, val: str) -> tuple[str, int]:
    """(줄, 값 시작 오프셋)."""
    q = r.choice(('"', "'")) if note in ("py", "js", "php", "rb") else '"'
    ind = r.choice(("", "", "  ", "    "))
    fmt = {
        "env": ("{k}={v}", ""), "export": ("export {k}={v}", ""), "yaml": (ind + "{k}: {v}", ""),
        "json": (ind + "\"{k}\": \"{v}\",", ""), "toml": ("{k} = \"{v}\"", ""), "py": ("{k} = " + q + "{v}" + q, ""),
        "js": (ind + "{k}: " + q + "{v}" + q + ",", ""), "go": (ind + "{k} := \"{v}\"", ""),
        "cs": ("var {k} = \"{v}\";", ""), "java": ("String {k} = \"{v}\";", ""), "php": ("${k} = " + q + "{v}" + q + ";", ""),
        "xml_tag": (ind + "<{k}>{v}</{k}>", ""), "xml_attr": (ind + "<add key=\"{k}\" value=\"{v}\" />", ""),
        "cli_long": ("$ app --{kl} {v}", ""), "cli_eq": ("$ app --{kl}={v} --verbose", ""),
        "docker_e": ("$ docker run -e {k}={v} -p 8080:80 app", ""), "header": ("{hk}: {v}", ""),
        "url_param": ("GET https://api.example.com/v1/items?{kl}={v}&page=2", ""),
        "log_kv": ("[2026-10-{d} 10:{m}:07] INFO request ok {kl}={v} status=200", ""),
        "label": ("{kt}{sp}{v}", ""), "ps_env": ("$env:{k}=\"{v}\"", ""), "properties": ("{kd}={v}", ""),
        "ini_space": ("{k} = {v}", ""), "set_win": ("set {k}={v}", ""),
        "rb": ("{k} = " + q + "{v}" + q, ""), "kt": ("val {k} = \"{v}\"", ""), "helm_set": ("$ helm upgrade app ./chart --set {kd}={v}", ""),
        "hcl": (ind + "{k}" + " " * r.randint(1, 8) + "= \"{v}\"", ""), "tf_var": ("TF_VAR_{k}={v}", ""),
        "dotted_yaml": ("spring.datasource.{kl}: {v}", ""),
    }[note][0]
    kl = key.lower().replace("_", "-")
    hk = r.choice(("X-Api-Key", "X-Auth-Token", "Api-Key", "Authorization", "X-Access-Token", "Private-Token"))
    kt = key.replace("_", " ").replace("-", " ").title()
    kd = key.lower().replace("_", ".")
    line = fmt.format(k=key, v="\x00", kl=kl, hk=hk, kt=kt, kd=kd, sp=" " * r.randint(2, 10),
                      d=f"{r.randint(1, 28):02d}", m=f"{r.randint(0, 59):02d}")
    if note == "header" and hk == "Authorization":
        line = line.replace("\x00", r.choice(("Bearer ", "Basic ", "token ", "Bearer ")) + "\x00")
    pos = line.index("\x00")
    return line.replace("\x00", val), pos


# 한국어·영어 문장 자리
_KO_SENT = ("{kw} {v} 이야", "{kw}는 {v} 입니다", "{kw}: {v}", "{kw} {v} 로 바꿨어요", "임시 {kw}는 {v} 입니다",
            "새 {kw} {v} 공유드려요", "{kw} 바뀜 → {v}", "{kw} {v}임 ㅋㅋ", "접속 {kw}: {v} (외부 공유 금지)",
            "{kw}은 {v} 로 설정했습니다", "아 그거 {kw} {v}", "{kw} 알려드릴게요 {v}")
_KO_KW = (("비밀번호", "password"), ("비번", "password"), ("암호", "password"), ("패스워드", "password"),
          ("토큰", "token"), ("API 키", "api_key"), ("인증키", "api_key"), ("시크릿", "api_key"), ("액세스 토큰", "token"))
_EN_SENT = ("the {kw} is {v}", "new {kw}: {v}", "use {v} as the {kw}", "{kw} = {v} (don't share)", "here's the {kw} {v}",
            "{kw} changed to {v}", "try logging in with {v}", "fyi {kw}: {v}")
_EN_KW = (("password", "password"), ("pw", "password"), ("passcode", "password"), ("token", "token"),
          ("api key", "api_key"), ("secret", "api_key"), ("access token", "token"))
_KO_NEG = ("{kw} 정책은 8자 이상입니다", "{kw} 재설정 링크는 메일로 보냈어요", "{kw} 바꾸는 법 알려주세요", "{kw} 만료일은 {v} 입니다",
           "{kw} 몇 번 틀리면 잠겨요?", "회의는 {v} 에 시작해요", "커밋 {v} 확인 부탁", "빌드 번호 {v} 배포 완료")


# ---------------------------------------------------------------------------------------------------------------
# 샘플 생성
# ---------------------------------------------------------------------------------------------------------------
class ProceduralGenerator:
    def __init__(self, seed: int = 0, split: str = "train"):
        self.f = Fakes(seed)
        self.r = self.f.r
        self.v = Values(self.f)
        self.split = split
        self.notes = _NOTATIONS_HOLDOUT if split == "holdout" else _NOTATIONS_TRAIN

    def _secret_value(self, typ: str) -> tuple[str, list[tuple[int, int]], str]:
        """(값, 정답 구간(값 기준), 타입). 키 이름이 password면 비밀번호, token이면 토큰 …(가끔은 엇갈리게)."""
        r = self.r
        if r.random() < 0.12:
            typ = r.choice(("password", "api_key", "token"))
        if typ == "password":
            v = self.v.password()
        elif typ == "token":
            v = self.v.token()
        else:
            v = self.v.api_key()
        return v, [(0, len(v))], typ

    def _line(self, positive: bool) -> tuple[str, list[tuple[int, int, str]]]:
        """설정·코드·CLI 한 줄. positive면 진짜 시크릿, 아니면 음성 값(플레이스홀더·코드 식·해시·일반 값)."""
        r = self.r
        note = r.choice(self.notes)
        if positive and r.random() < 0.15:     # 접속 문자열
            key = _case(r, [r.choice(("", "DATABASE", "DB", "MONGO", "REDIS", "AMQP", "SQL")), r.choice(("URL", "URI", "DSN", "CONNECTION_STRING", "CONN"))])
            val, rel = self.v.connection()
            line, pos = notation_line(r, note if note not in ("header", "url_param") else "env", key, val)
            return line, [(pos + a, pos + b, "connection_string") for a, b in rel]
        if positive:
            key, typ = key_name(r, self.split)
            val, rel, typ = self._secret_value(typ)
            line, pos = notation_line(r, note, key, val)
            return line, [(pos + a, pos + b, typ) for a, b in rel]
        kind = r.choices(("placeholder", "code", "hash", "plain", "neutral_secretish"), weights=(3, 2, 3, 3, 2))[0]
        if kind == "hash":
            val, ctxw = self.v.hash_like()
            if r.random() < 0.6:
                line = r.choice((f"{ctxw} {val}", f"  {ctxw}: {val}", f"{ctxw}={val}", f"\"{ctxw}\": \"{val}\","))
                pos = line.index(val)
                return line, [(pos, pos + len(val), "hash_or_id")]
            key = neutral_key(r)
            line, pos = notation_line(r, note, key, val)
            return line, [(pos, pos + len(val), "hash_or_id")]
        if kind == "plain":
            key = neutral_key(r)
            line, _ = notation_line(r, note, key, self.v.plain_value())
            return line, []
        if kind == "neutral_secretish":   # 키는 중립인데 값은 시크릿처럼 생긴 것 — 클라이언트 ID·버킷명 등(진짜 시크릿 아님)
            key = _case(r, [r.choice(_SERVICES), r.choice(("CLIENT_ID", "APP_ID", "PROJECT_ID", "ACCOUNT_ID", "BUCKET", "TENANT_ID"))])
            val = r.choice((self.v._s(HEX, 24), self.v._s(string.digits, 12), self.v._s(ALNUM, 20)))
            line, pos = notation_line(r, note, key, val)
            return line, [(pos, pos + len(val), "hash_or_id")]
        key, _typ = key_name(r, self.split)
        val = self.v.placeholder(key) if kind == "placeholder" else self.v.code_expr(key)
        line, pos = notation_line(r, note, key, val)
        return line, ([(pos, pos + len(val), "placeholder")] if kind == "placeholder" else [])

    def _sentence(self, positive: bool) -> tuple[str, list[tuple[int, int, str]]]:
        r = self.r
        ko = r.random() < 0.65
        if positive:
            kw, typ = r.choice(_KO_KW if ko else _EN_KW)
            val, rel, typ = self._secret_value(typ)
            tpl = r.choice(_KO_SENT if ko else _EN_SENT)
            line = tpl.format(kw=kw, v="\x00")
            pos = line.index("\x00")
            return line.replace("\x00", val), [(pos + a, pos + b, typ) for a, b in rel]
        kw, _ = r.choice(_KO_KW)
        val, _ = self.v.hash_like() if r.random() < 0.5 else (self.v.plain_value(), "")
        line = r.choice(_KO_NEG).format(kw=kw, v=val)
        spans = []
        if val in line and len(val) >= 7 and any(c.isdigit() for c in val) and r.random() < 1.0:
            p = line.index(val)
            spans.append((p, p + len(val), "hash_or_id"))
        return line, spans

    def _pair(self) -> tuple[str, list[tuple[int, int, str]]]:
        """계정/비번 쌍·CLI 로그인."""
        r = self.r
        pw = self.v.password()
        user = r.choice(("admin", "root", "deploy", "ops", self.f.en.user_name(), "postgres", "sa"))
        tpl = r.choice(("계정 {u} / {p}", "id: {u} / pw: {p}", "{u}/{p}", "login {u} {p}", "$ mysql -u {u} -p{p} -h db.internal",
                        "$ mysql -u {u} -p'{p}' app", "$ psql -U {u} -W {p}", "$ curl -u {u}:{p} https://nexus.internal/",
                        "$ docker login -u {u} -p {p} registry.internal", "$ redis-cli -a {p} ping",
                        "requirepass {p}", "{u}:{p}", "CREATE USER {u} IDENTIFIED BY '{p}';",
                        "ALTER USER {u} WITH PASSWORD '{p}';", "localhost:5432:*:{u}:{p}"))
        line = tpl.format(u=user, p="\x00")
        pos = line.index("\x00")
        return line.replace("\x00", pw), [(pos, pos + len(pw), "password")]

    def _fingerprint(self) -> tuple[str, list[tuple[int, int, str]]]:
        """SSH 키 지문. 공개키에서 나온 값이지만 정책상 가린다(2026-10-27: 미탐 최소화 원칙 + ScreenLeak 라벨 기준과 맞춤).
        docker digest(`sha256:<hex64>`)·커밋 해시는 계속 hash_or_id다 — 구분 근거는 `SHA256:` + base64 43자 + 'fingerprint' 문맥."""
        fp = "SHA256:" + self.v._s(B64, 43)
        line = self.r.choice(("The key fingerprint is: {fp}", "{fp} deploy@ci (ED25519)", "256 {fp} admin@host (ECDSA)",
                              "Fingerprint: {fp}", "ED25519 key fingerprint is {fp}.")).format(fp=fp)
        p = line.index(fp)
        return line, [(p, p + len(fp), "api_key")]

    def _code_line(self) -> tuple[str, list[tuple[int, int, str]]]:
        """식별자가 들어간 코드 한 줄 — 음성(hash_or_id). 키워드처럼 보이는 단어(token·key)가 식별자 안에 섞이기도 한다."""
        r = self.r
        ident = code_identifier(r)
        other = code_identifier(r)
        tpl = r.choice(("def {i}(self, {o}):", "class {I}({O}):", "from {o} import {i}", "    {o} = {i}({o2})",
                        "    self.{o} = {i}", "    return {i}.{o2}", "{i} = {o}.{o2}()", "    \"{i}\": {n},",
                        "assert {i} == {o}", "import {i}", "  at {i}({o}.java:{n})", "    {o}.{i} = None",
                        "log.info(\"{i} started\")", "@pytest.mark.parametrize(\"{i}\", [{n}])"))
        line = tpl.format(i=ident, o=other, o2=code_identifier(r), I=ident[:1].upper() + ident[1:], O="Base",
                          n=r.randint(0, 999))
        id_ = ident if ident in line else ident[:1].upper() + ident[1:]
        p = line.find(id_)
        return line, ([(p, p + len(id_), "hash_or_id")] if p != -1 and len(id_) >= 12 else [])

    def _pem(self) -> tuple[str, list[tuple[int, int, str]]]:
        lines = self.f.private_key_lines(self.r.randint(2, 6))
        text = "\n".join(lines)
        a = len(lines[0]) + 1                      # 본문만 정답 (BEGIN·END 머리줄 제외)
        return text, [(a, a + len("\n".join(lines[1:-1])), "private_key")]

    def _distractor_lines(self, k: int) -> list[str]:
        r = self.r
        pool = ("$ ls -la", "DEBUG = True", "import os", "def main():", "    return None", "}", "  - name: web",
                "INFO  Server started on :8080", "$ git status", "On branch main", "", "# 설정 파일", "// TODO",
                "  replicas: 3", "WARN  retrying in 5s", "SELECT * FROM users LIMIT 10;", "   at app.main(Main.java:12)",
                "✔ build ok", "네 확인했습니다", "ㅇㅋ", "PORT=8080", "LOG_LEVEL=info", "region: ap-northeast-2")
        return [r.choice(pool) for _ in range(k)]

    def sample(self) -> ProcSample:
        """여러 줄 블록 하나. 줄 2~8개 중 일부가 양성·음성 줄, 나머지는 잡음 줄."""
        r = self.r
        n = r.randint(1, 6)
        lines: list[tuple[str, list]] = []
        for _ in range(n):
            u = r.random()
            if u < 0.36:
                lines.append(self._line(positive=True))
            elif u < 0.64:
                lines.append(self._line(positive=False))
            elif u < 0.75:
                lines.append(self._code_line())
            elif u < 0.85:
                lines.append(self._sentence(positive=r.random() < 0.6))
            elif u < 0.94:
                lines.append(self._pair())
            elif u < 0.96:
                lines.append(self._fingerprint())
            else:
                lines.append(self._pem())
        for d in self._distractor_lines(r.randint(0, 3)):
            lines.insert(r.randint(0, len(lines)), (d, []))
        text, spans, pos = [], [], 0
        for i, (ln, sps) in enumerate(lines):
            spans += [(pos + a, pos + b, t) for a, b, t in sps]
            text.append(ln)
            pos += len(ln) + 1
        return ProcSample(text="\n".join(text), spans=spans, kind="lines")

# ---------------------------------------------------------------------------------------------------------------
# OCR 노이즈 (실측 보정) — 길이가 바뀌는 편집도 오프셋을 추적한다
# ---------------------------------------------------------------------------------------------------------------
# 2026-10-27 실화면 평가셋 v1 dev OCR 실측(data/analysis/v3/ocr_quality.py) + 10-24 분석의 오류 유형.
# 기존 augment.CONFUSIONS(손으로 쓴 표)에 없던 것: 대소문자 혼동(W→w, v→V, K→k, l→L), 유니코드 기호(–, ×, “”), @→a, 공백 삽입·삭제.
SUBST = {
    "O": "0", "0": "O", "W": "w", "w": "W", "I": "l", "l": "I", "i": "l", "1": "l", "-": "–", "x": "×",
    "@": "a", "v": "V", "V": "v", "K": "k", "k": "K", "S": "s", "s": "S", "C": "c", "c": "C", "Z": "z", "z": "Z",
    "o": "0", "B": "8", "5": "S", "8": "B", "\"": "“", "'": "‘", "=": "-", ":": ";", ".": ",", "_": " ", "|": "l",
    "g": "q", "9": "g", "u": "v", "Q": "O", "U": "V", "P": "p", "p": "P", "Y": "y", "y": "Y", "X": "x", "M": "m",
}


def ocr_noise_tracked(text: str, spans: list[tuple[int, int, str]], rate: float, r: random.Random,
                      space_rate: float = 0.004) -> tuple[str, list[tuple[int, int, str]]]:
    """문자 치환(rate) + 공백 삽입·삭제(space_rate). 스팬 오프셋을 새 텍스트 기준으로 옮긴다."""
    out: list[str] = []
    new_pos = [0] * (len(text) + 1)
    for i, ch in enumerate(text):
        new_pos[i] = len(out)
        u = r.random()
        if ch == " " and u < space_rate * 3:          # 공백 삭제 (OCR이 붙여 읽음)
            continue
        if ch != "\n" and u < rate and ch in SUBST:
            ch = SUBST[ch]
        out.append(ch)
        if ch not in " \n" and r.random() < space_rate:  # 공백 삽입 (OCR이 값 중간을 띄움)
            out.append(" ")
    new_pos[len(text)] = len(out)
    new = "".join(out)
    moved = []
    for a, b, t in spans:
        na, nb = new_pos[a], new_pos[b]
        while nb > na and new[nb - 1] == " ":
            nb -= 1
        if nb > na:
            moved.append((na, nb, t))
    return new, moved
