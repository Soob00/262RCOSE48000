"""rules-v3.10: 레드팀 실사용 세트의 미탐 48건을 봉인 세트 분석 담당이 유형으로 정리해 준 것(값·화면 문장 없이 구조만)을 고친 것.

모델 담당은 세트를 보지 않았다. 아래 예시는 분석 담당이 구조만 같게 새로 지어낸 값이고, 좌표는 OCR 조각(병합 전) 배치다.
유형 번호는 docs/MODEL_CARD.md §3-7의 표와 같다.
"""
import pytest

from pixelclean.blocks.merge import merge_lines
from pixelclean.detect.pipeline import detect
from pixelclean.schema import AUX_TYPES, TextLine

PW28 = "Hq7ZtLm2XwRk9PdNc4VbYs6JfGa8"
PW24 = "tR8mQw2xk4ZpLhN7cV5bYs3J"
HEX48 = "9b04e7c1a35f82d60e4b7a19c3f5028d6e1b47a0c92f35d8"
HEX32 = "4c1e09b7a52d8f306e7b1a94c05d2f83"
KO1, KO2 = "점검 내용을 정리하는 중입니다.", "값 반영 뒤 다음 단계로 넘어갑니다."
# 개인 키 본문 줄(지어낸 base64)
B = ["RHqsmLVnAaMerwhJDJZypZXIbZsLhnjQIj5pQkFuG7Z1XTN1dJAIz9Shb7qZ",
     "IkZXGeRufuC3iDje+3536/u9zK+n21xp2A4ql/oL9tTsZ7sZEnpnQiKYba+H",
     "YpI6ZCXdF+Z381g/1dyEfzqn/C2XoxuMkWVZFYmCu2OF/wrrjAlz+LeTsBwi",
     "9VamUiIlYciZc8GWRQEG577WL6TpBgHkkTcKmwz9rDNFecC2XBndAwDOQnDt",
     "oNIQnCm/8zVu4MoJgIdwFoxl6Odqrpr39tp2fCIT5ejHUEuA1gNObCmQhAwb",
     "8M25Yx9h3Bjp+nIH7to7dkdqbGJRDbg1YWC7ZgvMBelFgMffhfm1jKvZgavB"]


def masked(text: str) -> list[tuple[str, str]]:
    return [(text[sp.start:sp.end], sp.type) for sp in detect([text], mode="full", scope="mvp") if sp.type not in AUX_TYPES]


def L(text: str, x: float, y: float, w: float, h: float) -> TextLine:
    return TextLine(text=text, box=(x, y, w, h), confidence=0.95)


def leaked(raw: list[TextLine], pieces: list[str]) -> list[str]:
    """조각(줄 전체 또는 줄의 일부) 가운데 80% 미만으로 가려진 것."""
    blocks = merge_lines(raw)
    spans = [s for s in detect(blocks, mode="full", scope="mvp") if s.type not in AUX_TYPES]
    out = []
    for p in pieces:
        best, found = 0.0, False
        for bi, b in enumerate(blocks):
            for ln, off in zip(b.lines, b.line_offsets()):
                if p in ln.text:
                    found = True
                    a = off + ln.text.find(p)
                    hit = sum(any(s.block == bi and s.start <= i < s.end for s in spans) for i in range(a, a + len(p)))
                    best = max(best, hit / len(p))
        assert found, p
        if best < 0.8:
            out.append(p)
    return out


# ---- 유형 1·2: 접속 문자열의 구분자 옆 OCR 공백, `//` 탈락 ----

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


# ---- 유형 3·5: 타입 주석이 붙은 할당, 구분자와 따옴표 사이의 한두 글자 ----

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


# ---- 유형 4·6·7: 구분자를 잃은 키-값, 값 안의 공백, `=`를 `-`로 읽음 ----

@pytest.mark.parametrize("value", ["PineDusk672_", "ValeMaple083!"])
def test_value_glued_to_snake_case_key(value):
    assert masked(f"service_name quota-sync\nretry_limit 3\nmailer_password{value}") == [(value, "password")]


@pytest.mark.parametrize("text", ["reset_passwordV2Handler", "old_password2FARequired", "user_passwordHash"])
def test_glued_key_ignores_identifiers(text):
    assert masked(text) == []


def test_env_password_with_ocr_spaces_and_leading_dash():
    assert masked(f"{KO1}\nDB_PASSWORD=-kTqW7NLp XbRc mh42vzsdfYe\n{KO2}") == [("-kTqW7NLp XbRc mh42vzsdfYe", "password")]
    assert masked("DB_PASSWORD=kTqW7NLp XbRc mh42vzsdfYe") == [("kTqW7NLp XbRc mh42vzsdfYe", "password")]
    # 뒤가 명령·다른 할당이면 값은 첫 조각까지
    assert masked("PGPASSWORD=abc123 psql -h db.internal") == [("abc123", "password")]
    assert masked("DB_PASSWORD=Abc123 DB_PORT=5432") == [("Abc123", "password")]
    # 대시·밑줄로 시작하는 식별자·옵션은 여전히 값이 아니다
    assert masked("password=_password") == [] and masked("token=-verbose") == [] and masked("PASSWORD=--stdin-pass1") == []


def test_equals_read_as_dash_after_env_key():
    assert masked(f"{KO1}\nCLIENT SECRET-{HEX48}\nDB_PASSWORD=vKtQwnLPxb-RcmhGzsdfYeTA")[0] == (HEX48, "api_key")
    assert masked(f"{KO1}\nDB_PASSWORD-YfwzyzMTICeUDmoYFtnsK\n{KO2}") == [("YfwzyzMTICeUDmoYFtnsK", "password")]
    assert masked("API-KEY-ROTATION-PROCEDURE") == [] and masked("SECRET-MANAGEMENTOVERVIEW2024") == []
    assert masked("X-AUTH-TOKEN-abcdef0123456789abcd") == []


# ---- 유형 8·9: 키만 있는 줄 아래의 값, 줄바꿈 꼬리 옆의 보낸 시각 ----

def test_value_wrapped_below_key_only_line():
    raw = [L("값은 이걸로 넣어 주세요", 337, 970, 351, 50), L("client_secret=", 337, 1031, 337, 53),
           L(HEX48[:25], 338, 1089, 686, 51), L(HEX48[25:], 337, 1148, 636, 50)]
    assert leaked(raw, [HEX48[:25], HEX48[25:]]) == []


def test_wrapped_tail_beside_chat_timestamp():
    # 내가 보낸 말풍선의 마지막 줄 왼쪽에 보낸 시각 — 조각 잇기가 `오후 3:47 5432/svc` 한 줄로 만든다
    raw = [L("접속 정보 공유합니다.", 381, 541, 332, 24), L(f"postgres://svc:{PW24}@ledger-pg.corp:", 172, 592, 542, 26),
           L("5432/svc", 170, 616, 85, 28), L("3:47", 111, 630, 46, 20), L("오후", 76, 631, 36, 18)]
    assert leaked(raw, [f"postgres://svc:{PW24}@ledger-pg.corp:", "5432/svc"]) == []
    blocks = merge_lines(raw)
    assert not [s for s in detect(blocks, mode="full", scope="mvp") if "3:47" in blocks[s.block].text[s.start:s.end]]   # 시각은 가리지 않는다


# ---- 유형 10·11·12: 개인 키의 줄바꿈 꼬리와 머리줄 ----

def test_single_character_pem_tail_in_its_own_block():
    raw = [L("-----BEGIN PRIVATE KEY-..-", 16, 63, 164, 14), L(B[0], 13, 79, 457, 20), L("dQ3fT", 13, 99, 44, 14),
           L(B[1], 12, 115, 456, 20), L("+", 16, 139, 7, 7), L(B[2], 12, 151, 458, 20), L("Kp9", 12, 169, 30, 18),
           L(B[3], 12, 187, 453, 20), L("xW4m", 12, 205, 35, 18), L("---END PRIVATE KEY--", 22, 223, 137, 14)]
    assert leaked(raw, [B[0], "dQ3fT", B[1], "+", B[2], "Kp9", B[3], "xW4m"]) == []


def test_pem_header_without_trailing_dashes():
    raw = [L("-----BEGIN PRIVATE KEY", 17, 80, 143, 15), L(B[0], 12, 97, 454, 20), L("G7hd", 11, 114, 39, 21), L(B[1], 12, 133, 456, 19),
           L("+nRq", 13, 151, 36, 18), L(B[2], 13, 168, 455, 21), L("uTeaV", 12, 187, 39, 17), L("--END PRIVATE KEY---", 18, 205, 152, 13)]
    assert leaked(raw, [B[0], "G7hd", B[1], "+nRq", B[2], "uTeaV"]) == []
    # 뒤 대시가 없을 때는 앞 대시가 둘 이상이어야 한다 — 마크다운 목록 항목은 머리줄이 아니다
    assert masked("- BEGIN PRIVATE KEY\nrotate the deploy key every quarter and tell the team") == []


def test_word_shaped_pem_tails_in_ide_with_line_numbers():
    raw = [L("4 -----BEGIN PRIVATE KEY- ---", 36, 68, 233, 16)]
    tails, ys = ["hT2K", "wmfe", "ZQab", "rnyk", "vde8", "MKHR"], [86, 132, 175, 220, 264, 308]
    for i in range(6):
        num = 5 + i
        raw.append(L(f"{num} {B[i]}", 37 if num < 10 else 28, ys[i], 498 if num < 10 else 508, 20))
        raw.append(L(tails[i], 69, ys[i] + 23, 37, 18))
    raw.append(L("11 -----END PRIVATE KEY----.", 28, 353, 232, 19))
    assert leaked(raw, [x for i in range(6) for x in (B[i], tails[i])]) == []
    blocks = merge_lines(raw)
    got = [blocks[s.block].text[s.start:s.end] for s in detect(blocks, mode="full", scope="mvp") if s.type not in AUX_TYPES]
    assert not [g for g in got if g.split()[0].isdigit() and len(g.split()[0]) <= 2]   # 줄 번호는 가리지 않는다


def test_short_line_after_pem_body_is_not_a_tail_without_more_key_below():
    # 본문 줄 아래 짧은 줄이라도 그 아래에 본문·END 줄이 없으면 키 다음의 평범한 줄이다
    raw = [L("-----BEGIN PRIVATE KEY-----", 12, 60, 176, 15), L(B[0], 12, 79, 457, 20), L(B[1], 12, 99, 456, 20),
           L("-----END PRIVATE KEY-----", 12, 119, 170, 15), L("README", 12, 160, 54, 18), L("thanks", 12, 190, 50, 18)]
    assert leaked(raw, [B[0], B[1]]) == []
    assert sorted(leaked(raw, ["README", "thanks"])) == ["README", "thanks"]
