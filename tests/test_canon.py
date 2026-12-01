"""rules-v3.9 (2026-11-30): OCR 구분자 잡음 뷰(detect/canon.py), 타입 주석 할당, D3 일반화, PEM 머리줄·꼬리 줄·영역 박스, PIN.

레드팀 실화면 미탐 유형을 일반화한 회귀 테스트다. 값은 전부 여기서 지은 가짜 값이다(레드팀 값을 저장소에 옮기지 않는다).
"""
import pytest

from pixelclean.blocks.backmap import spans_to_boxes
from pixelclean.detect.canon import ocr_canonical, to_raw
from pixelclean.detect.pipeline import detect
from pixelclean.schema import AUX_TYPES, Block, TextLine


def masked(text: str) -> list[str]:
    return [text[sp.start:sp.end] for sp in detect([text], mode="full") if sp.type not in AUX_TYPES]


def hidden(text: str, value: str) -> bool:
    """값 전체가 가린 스팬 하나 안에 있나 (원문 엔트로피가 키까지 한 덩어리로 가려도 값은 덮인다 — 동결판과 같은 동작)."""
    return any(value in m for m in masked(text))


# ---- 뷰: 원문 위치 대응 ----

@pytest.mark.parametrize("text", [
    "DATABASE_URL=postgres: //app : Wq7 Lm2xRt9KpZ4@orders-db . internal: 5432/app",
    "CLIENT SECRET-3f9a0c1e7b2d4a6c8e0f1a3b5c7d9e1f",
    "smtp_passwordRiverStone731_",
    "DB_PASSWORD=Kq7-mPz2 Wn4x Lr8vTq",
    "plain text without noise",
])
def test_view_maps_back_to_raw(text):
    view, idx = ocr_canonical(text)
    assert len(idx) == len(view) + 1 and idx[-1] == len(text)
    assert idx == sorted(idx)   # 순서를 바꾸지 않는다 — 지우거나 끼워 넣기만
    for i, c in enumerate(view):
        assert c == text[idx[i]] or c in "=_/"   # 끼워 넣은·바꾼 글자는 구분자뿐
    a, b = to_raw(0, len(view), idx)
    assert (a, b) == (0, len(text)) or view != text


# ---- 뷰가 되살리는 값 (OCR 잡음 종류마다) ----

@pytest.mark.parametrize("text,value", [
    # 1. URL 구분자 옆 공백 — 자격증명 URL은 통째로 (룰북 D1)
    ("DATABASE_URL=postgres: //app: Wq7Lm2xRt9KpZ4Vn@orders-db. internal: 5432/app",
     "postgres: //app: Wq7Lm2xRt9KpZ4Vn@orders-db. internal: 5432/app"),
    ("DATABASE_URL=postgres: //app : Wq7Lm2xRt9KpZ4Vn@orders-db . internal: 5432/app",
     "postgres: //app : Wq7Lm2xRt9KpZ4Vn@orders-db . internal: 5432/app"),
    # 2·3. 키 이름 `_`→공백, `=`→`-` (16진수 시크릿도 키 이름 자리면 가린다 — D3 일반화)
    ("CLIENT SECRET-3f9a0c1e7b2d4a6c8e0f1a3b5c7d9e1f2a4b6c8d", "3f9a0c1e7b2d4a6c8e0f1a3b5c7d9e1f2a4b6c8d"),
    ("DB_PASSWORD-Tz8qLm2Wx9Kp", "Tz8qLm2Wx9Kp"),
    ("DB_PASSWORD-admin", "admin"),                           # 환경변수 키의 약한 값 (룰북 D2)
    ("password-vk81mz", "vk81mz"),
    # 4. 구분자 누락
    ("smtp_passwordRiverStone731_", "RiverStone731_"),
    # 5. 공백이 올 수 없는 자리의 공백
    ("DATABASE_URL=postgres://app:Wq7 Lm2xRt9KpZ4@orders-db.internal:5432/app",
     "postgres://app:Wq7 Lm2xRt9KpZ4@orders-db.internal:5432/app"),
    ("DB_PASSWORD=-Kq7mPz2 Wn4x Lr8vTq", "-Kq7mPz2 Wn4x Lr8vTq"),
    ("배포 설정을 확인하고 있습니다.\nDB_PASSWORD=-Kq7mPz2 Wn4x Lr8vTq", "-Kq7mPz2 Wn4x Lr8vTq"),   # 둘째 줄 이하
    ("접속주소: amqp:/svcuser:Bright @482$@mq.cluster.local:5672/app",          # '/' 하나 + 비밀번호 속 '@' 앞 공백
     "amqp:/svcuser:Bright @482$@mq.cluster.local:5672/app"),
    # 7. 구분자와 여는 따옴표 사이에 끼인 글자 (OCR이 빈칸을 글자로 읽음)
    ('"X-Api-Key":P"3f9a0c1e7b2d4a6c8e0f1a3b5c7d9e1f"', "3f9a0c1e7b2d4a6c8e0f1a3b5c7d9e1f"),
    # 키워드 혼동 글자 — 복합어 뒷부분 (`REDIS_PASSW0RD`, O→0)
    ("REDIS_PASSW0RD=MapleRiver204!", "MapleRiver204!"),
    # 6. 스킴 뒤 `//` 누락
    ("DATABASE_URL=postgres:app:Wq7Lm2xRt9KpZ4@orders-db.internal:5432/app",
     "postgres:app:Wq7Lm2xRt9KpZ4@orders-db.internal:5432/app"),
])
def test_ocr_noise_variants_are_masked(text, value):
    assert hidden(text, value), masked(text)


def test_token_param_inside_share_link_survives_dash_separator():
    text = "https://docs.google.com/document/d/Qa1Zx9Lm3Kp7Wt/edit?token-Rv8mQz2LkP9xWn4Tq7Ys"
    assert hidden(text, "Rv8mQz2LkP9xWn4Tq7Ys"), masked(text)


@pytest.mark.parametrize("text", [
    "api-key-rotation",                 # 케밥 이름: '-' 뒤가 값 모양이 아니다
    "run with --password-stdin",
    "/blog/secret-santa-2024",          # 경로 조각의 '-'는 구분자가 아니다
    "user.passwordReset2FA()",          # 식별자
    "GREETING=hello world",             # 시크릿 키가 아닌 .env 값
    "password = username",              # 코드 할당 (`=` 옆 공백은 지우지 않는다 — 룰북 D2)
    "Note: see the docs at https://example.com /path",
    'msg = f"hello {name}"',            # 문자열 접두어는 끼인 글자가 아니다 (뷰에서 지워져도 값이 아니다)
])
def test_view_does_not_invent_secrets(text):
    assert masked(text) == [], masked(text)


# ---- 타입 주석 할당 ----

@pytest.mark.parametrize("text,value", [
    ('smtp_password: str = "Birch92!Lake"', "Birch92!Lake"),
    ("api_token: Optional[str] = 'Zq81kLmQ0p9RtX'", "Zq81kLmQ0p9RtX"),
])
def test_type_annotated_assignment(text, value):
    assert hidden(text, value), masked(text)


@pytest.mark.parametrize("text", ["password: str = None", 'def login(password: str = ""):',
                                  'api_key: str = os.environ["API_KEY"]'])
def test_type_annotation_without_literal_is_not_masked(text):
    assert masked(text) == [], masked(text)


# ---- D3 일반화: 키 이름 자리 값은 해시처럼 생겨도 가림 (REDTEAM_GUIDE 4절) ----

def test_hex_secret_under_key_on_previous_line_is_masked_for_review():
    text = "client_secret=\n3f9a0c1e7b2d4a6c8e0f1a3b5c7d9e1f2a4b6c8d"
    got = [(text[sp.start:sp.end], sp.reason) for sp in detect([text]) if sp.type not in AUX_TYPES]
    assert got == [("3f9a0c1e7b2d4a6c8e0f1a3b5c7d9e1f2a4b6c8d", "needs_review")], got


@pytest.mark.parametrize("text", [
    "commit_sha=3f9a0c1e7b2d4a6c8e0f1a3b5c7d9e1f2a4b6c8d",   # 키 이름이 해시를 밝힌다
    "image_digest: 3f9a0c1e7b2d4a6c8e0f1a3b5c7d9e1f2a4b6c8d0e1f2a3b4c5d6e7f",
    'return {"X-Api-Key": API_KEY, "Accept": "application/json"}',   # 상수 참조 — 적어 둔 값이 아니다
    '"key":"invoices/nov.pdf"',
])
def test_keyed_slot_rescue_keeps_hash_and_code_gray(text):
    assert masked(text) == [], masked(text)


# ---- PEM: 머리줄은 줄 단위, 꼬리 줄은 본문, 박스는 영역 ----

_BODY = ["MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC7", "Vu", "q8Lm2Zx7Wp4Kt9Rn3Ys6Bv1Hc5Jd0Fg8Mk2Qw7Ex4Tz9Ua3Ri6"]


def test_pem_header_with_ocr_dots_is_not_masked():
    text = "-----BEGIN PRIVATE KEY-..-\n" + "\n".join(_BODY) + "\n.--END PRIVATE KEY-...-"
    got = masked(text)
    assert got and all("BEGIN" not in v and "END" not in v and not v.startswith((".", "-")) for v in got), got
    assert any(_BODY[0] in v for v in got)


def test_pem_short_wrapped_tail_lines_across_blocks():
    texts = ["-----BEGIN PRIVATE KEY-----", "\n".join(_BODY + ["12"]), "-----END PRIVATE KEY-----"]
    got = [texts[sp.block][sp.start:sp.end] for sp in detect(texts) if sp.type == "private_key"]
    assert "Vu" in got and "12" not in got, got   # 접힌 꼬리 줄은 본문, 숫자만인 줄(IDE 줄 번호)은 아니다


def test_pem_box_covers_unread_gap_between_body_lines():
    def line(t, y):
        return TextLine(text=t, box=(10.0, y, 8.0 * len(t), 16.0))
    # 둘째 줄과 셋째 줄 사이(y 40~56)에 OCR이 못 읽은 한 글자 꼬리 줄이 있다
    blocks = [Block(lines=[line("-----BEGIN PRIVATE KEY-----", 0.0), line(_BODY[0], 20.0), line(_BODY[2], 58.0),
                           line("-----END PRIVATE KEY-----", 78.0)])]
    boxes = [b.box for b in spans_to_boxes(blocks, detect(blocks)) if b.type == "private_key"]
    assert any(y <= 40 and y + h >= 56 for _, y, _, h in boxes), boxes


# ---- PIN: 'pin' 바로 뒤 숫자 4~8자리(또는 묶음) ----

@pytest.mark.parametrize("text,value", [
    ("Debugger PIN: 482-913-207", "482-913-207"),                       # Flask·Werkzeug 디버거
    ("softhsm2-util --init-token --slot 0 --pin 5172 --so-pin 9364", "5172"),
    ("softhsm2-util --init-token --slot 0 --pin 5172 --so-pin 9364", "9364"),
    ("pkcs11:token=dev;object=signer?pin-value=6038", "6038"),
    ("deploy pin - 381946", "381946"),                                   # 배포 승인 (공백 낀 대시)
])
def test_pin_codes_are_masked(text, value):
    assert value in masked(text), masked(text)


@pytest.mark.parametrize("text", [
    "LED_PIN = 13",                 # GPIO 핀 번호 (1~2자리)
    "pinMode(7, OUTPUT);",
    "pin the version to 2.0",
    "pinned: true",
    "spin 1234 times",              # 단어 속 'pin'
])
def test_pin_lookalikes_are_not_masked(text):
    assert masked(text) == [], masked(text)
