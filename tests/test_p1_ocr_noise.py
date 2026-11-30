"""P1 — OCR이 구분자·공백을 틀려도 후보를 만든다: 접속 문자열의 구분자 옆 공백·빠진 슬래시, 타입 주석 할당, 따옴표 앞 잡글자, 값 안의 공백, 비밀번호 파라미터의 #, 키 글자 오독.

docs/PLAN_v3.12.md의 문제 G1. 사례의 값은 전부 지어낸 것이다. 좌표가 있는 사례는 OCR 조각(병합 전) 배치다.
"""
import pytest

from pixelclean.blocks.merge import merge_lines
from pixelclean.detect.pipeline import detect
from pixelclean.detect.rules.structural import match_keyword
from pixelclean.schema import AUX_TYPES, Block, TextLine

PW28 = "Hq7ZtLm2XwRk9PdNc4VbYs6JfGa8"
PW24 = "tR8mQw2xk4ZpLhN7cV5bYs3J"
HEX40 = "c82334673df5120ac90548c3760f5ee4b242281f"
HEX48 = "9b04e7c1a35f82d60e4b7a19c3f5028d6e1b47a0c92f35d8"
HEX32 = "4c1e09b7a52d8f306e7b1a94c05d2f83"
KO1, KO2 = "점검 내용을 정리하는 중입니다.", "값 반영 뒤 다음 단계로 넘어갑니다."
JWT = ["eyJhbGciOiAiSFMyNTYiLCAidHlwljoglkpXVCJ9.eyJzd", "WliOiAiMzM5NDcyNDkoNSIsICJuYW1lJjoglmJyYW5k",
       "b25wcmFOdCIsICJpYXQiOiAxNzAwMDAwMDAwfQE", "hGFDBA6IMwIC905CO_mgvK_OF4MVKoAcTYGmQ41", "ehM"]   # OCR이 둘째 점을 `E`로 읽은 JWT
# 개인 키 본문 줄(지어낸 base64)
B = ["RHqsmLVnAaMerwhJDJZypZXIbZsLhnjQIj5pQkFuG7Z1XTN1dJAIz9Shb7qZ",
     "IkZXGeRufuC3iDje+3536/u9zK+n21xp2A4ql/oL9tTsZ7sZEnpnQiKYba+H",
     "YpI6ZCXdF+Z381g/1dyEfzqn/C2XoxuMkWVZFYmCu2OF/wrrjAlz+LeTsBwi",
     "9VamUiIlYciZc8GWRQEG577WL6TpBgHkkTcKmwz9rDNFecC2XBndAwDOQnDt",
     "oNIQnCm/8zVu4MoJgIdwFoxl6Odqrpr39tp2fCIT5ejHUEuA1gNObCmQhAwb",
     "8M25Yx9h3Bjp+nIH7to7dkdqbGJRDbg1YWC7ZgvMBelFgMffhfm1jKvZgavB"]


def masked(text: str) -> list[tuple[str, str]]:
    """가린 글자와 타입 (글자만 넣는 사례)."""
    return [(text[sp.start:sp.end], sp.type) for sp in detect([text], mode="full", scope="mvp") if sp.type not in AUX_TYPES]


def masked_text(text: str, **kw) -> list[str]:
    return [text[sp.start:sp.end] for sp in detect([text], mode="full", **kw) if sp.type not in AUX_TYPES]


def L(text: str, x: float, y: float, w: float, h: float) -> TextLine:
    return TextLine(text=text, box=(x, y, w, h), confidence=0.95)


def screen(*rows: tuple[str, float, float]) -> list[Block]:
    """(글자, x, y) 줄들 — 줄마다 블록 하나. 글자 폭 9, 줄 높이 16."""
    return [Block(lines=[TextLine(text=t, box=(x, y, 9.0 * len(t), 16.0))]) for t, x, y in rows]


def masked_on(blocks: list[Block], **kw) -> list[str]:
    return sorted(blocks[sp.block].text[sp.start:sp.end] for sp in detect(blocks, mode="full", **kw) if sp.type not in AUX_TYPES)


def leaked(raw: list[TextLine], pieces: list[str]) -> list[str]:
    """조각(줄 전체 또는 줄의 일부) 가운데 80% 미만으로 가려진 것. 짧은 조각은 줄 전체일 때만 그 줄로 본다."""
    blocks = merge_lines(raw)
    spans = [s for s in detect(blocks, mode="full", scope="mvp") if s.type not in AUX_TYPES]
    out = []
    for p in pieces:
        best, found = 0.0, False
        for bi, b in enumerate(blocks):
            for ln, off in zip(b.lines, b.line_offsets()):
                if p == ln.text.strip() or (len(p) > 4 and p in ln.text):
                    found = True
                    a = off + ln.text.find(p)
                    best = max(best, sum(any(s.block == bi and s.start <= i < s.end for s in spans) for i in range(a, a + len(p))) / len(p))
        assert found, p
        if best < 0.8:
            out.append(p)
    return out


@pytest.mark.parametrize("url", [
    "postgresql+psycopg2://svc:Tiger_49x@db.acme.io:5432/app",
    "mysql+pymysql://admin:qwer_729!!@10.0.2.87:3306/orders?sslmode=require",
])
def test_driver_suffixed_connection_string_is_masked_whole(url):
    assert masked_text(f'engine = create_engine("{url}")') == [url]


def test_ocr_macron_dash_is_normalized():
    assert masked_text("sshpass ¯p 'Tiger_49x!' ssh deploy@10.0.3.17") == ["Tiger_49x!"]


@pytest.mark.parametrize("url", [
    f"postgres: //svc : {PW28}@ledger-pg. corp: 5432/svc",                 # 큰 글씨 터미널: 쌍점·점 뒤마다 공백
    f"postgres: //svc:{PW28}@ledger-pg.corp:5432/svc",                     # 스킴 쌍점 뒤
    "mongodb://indexer: tR8mQw2x-k4ZpLhN@store-1:27017/tickets",           # 사용자명 쌍점 뒤
    f"postgres://svc:{PW28}@ledger-pg . corp : 5432/svc",                  # 호스트 점 앞, 포트 쌍점 앞뒤
    "postgres://svc:Hq 7ZtLm2XwRk9PdNc4VbYs6JfGa8@ledger-pg.corp:5432/svc",   # 비밀번호 안 공백 하나
    f"postgres:svc:{PW28}@ledger-pg.corp:5432/svc",                        # `//`를 통째로 빠뜨림
])
def test_connection_string_with_ocr_spaces_is_masked_whole(url):
    assert masked(f"{KO1}\nDATABASE_URL={url}\n{KO2}") == [(url, "connection_string")]


@pytest.mark.parametrize("text,want", [
    ("redis://cache: see admin@example.com for access", []),                                  # 쌍점 뒤 조각이 짧은 문장
    ("url: postgres://localhost: 5432/app", []),
    ("postgresql://user: password@localhost:5432/app", []),                                   # 예시값 판정(D2)은 공백이 있어도 같다
    ("postgres: //user:password@localhost:5432/app", []),
    ("mysql:host=localhost;dbname=app;user=root", []),                                        # PDO DSN — 슬래시 없는 꼴이 아니다
    ("mongodb://indexer:tR8mQw2x@store-1:27017/tickets : 30 replicas",
     [("mongodb://indexer:tR8mQw2x@store-1:27017/tickets", "connection_string")]),            # 끝난 접속 문자열 뒤의 문장
])
def test_spaced_connection_string_does_not_swallow_prose(text, want):
    assert masked(text) == want


def test_wrapped_connection_string_with_space_after_username_colon():
    # IDE(줄 번호): 첫 줄이 `…@led`에서 끊기고 둘째 줄은 들여쓴 x의 별도 블록
    raw = [L("3 " + KO1, 36, 44, 234, 19), L(f"4 DATABASE_URL=postgres://svc: {PW28}@led", 36, 68, 499, 18),
           L("ger-pg.corp:5432/svc", 70, 88, 190, 20), L("5 CLIENT_SECRET=" + HEX48[:46], 36, 112, 499, 18)]
    assert leaked(raw, [f"postgres://svc: {PW28}@led", "ger-pg.corp:5432/svc"]) == []


def test_typed_assignment_with_quoted_value():
    text = ('@dataclass\nclass AppConfig:\nmailer_password: str = "CopperFinch482?"\n'
            'notary_secret: str = "v3kWq8ZrT1mNx7LcYd5HsBf2JgPa9eUo4RtKiX6M"\nvault_password: str ="MapleDusk731_"\nmailer_host: str ="courier.corp"')
    assert masked(text) == [("CopperFinch482?", "password"), ("v3kWq8ZrT1mNx7LcYd5HsBf2JgPa9eUo4RtKiX6M", "api_key"),
                            ("MapleDusk731_", "password")]
    assert masked('password: string = "Tiger_49x!";') == [("Tiger_49x!", "password")]            # TypeScript


@pytest.mark.parametrize("text", [
    'api_key_header: str = "X-API-Key"', 'token_type: str = "bearer"', 'password: str = "password"',
    "password: Optional[str] = None", 'def login(username: str, password: str = "") -> bool:',
    'secret: str = Field(default="changeme123")', 'token_url: str = "/auth/token"', 'password_field: str = "hashed_password"',
])
def test_typed_assignment_ignores_types_names_and_defaults(text):
    assert masked(text) == []


def test_stray_letters_between_separator_and_quote():
    # OCR이 쌍점과 여는 따옴표 사이에 한 글자를 끼워 읽은 JSON, 파이썬 문자열 접두어
    assert masked('"headers":{\n"Accept-Language":"ko-KR"\n"X-Api-Key":R"' + HEX32 + '"\n},') == [(HEX32, "api_key")]
    assert masked('password = rb"Tiger_49x!"') == [("Tiger_49x!", "password")]
    assert masked('password = f"{user}:{pw}"') == []
    assert masked('token = r"\\d{6}-[a-z]+"') == []


def test_env_password_with_ocr_spaces_and_leading_dash():
    assert masked(f"{KO1}\nDB_PASSWORD=-kTqW7NLp XbRc mh42vzsdfYe\n{KO2}") == [("-kTqW7NLp XbRc mh42vzsdfYe", "password")]
    assert masked("DB_PASSWORD=kTqW7NLp XbRc mh42vzsdfYe") == [("kTqW7NLp XbRc mh42vzsdfYe", "password")]
    # 뒤가 명령·다른 할당이면 값은 첫 조각까지
    assert masked("PGPASSWORD=abc123 psql -h db.internal") == [("abc123", "password")]
    assert masked("DB_PASSWORD=Abc123 DB_PORT=5432") == [("Abc123", "password")]
    # 대시·밑줄로 시작하는 식별자·옵션은 여전히 값이 아니다
    assert masked("password=_password") == [] and masked("token=-verbose") == [] and masked("PASSWORD=--stdin-pass1") == []


@pytest.mark.parametrize("text,value", [
    ("jdbc:mysql://db.internal/app?user=root&password=Maple#2997*", "Maple#2997*"),        # 비밀번호 파라미터는 `#`에서 끊지 않는다
    ("CREATE USER{'app'@'%' IDENTIFIED EBY 'Copper_7648*x';", "Copper_7648*x"),            # OCR이 글자를 끼움
    ('mailer password: str "Winter#7135!ru"', "Winter#7135!ru"),                            # `=`와 `_`를 빠뜨림
    ("6 DB_PASSHoRD=Harbor_1970!", "Harbor_1970!"),                                         # 대문자 키의 글자 오독
])
def test_candidates_survive_ocr_noise(text, value):
    assert [m[0] for m in masked(text)] == [value]


def test_fuzzy_last_part_only_for_upper_case_keys():
    assert match_keyword("DB_PASSHoRD") == "password" and match_keyword("MYSQL_R00T_PASSNORD") == "password"
    assert match_keyword("user_passed") is None and match_keyword("num_tokenz") is None
    assert masked("https://api.acme.io/v1/items?token=abc123def456ghi789#section") == [("abc123def456ghi789", "token")]   # 토큰은 여전히 `#`에서 끊는다
