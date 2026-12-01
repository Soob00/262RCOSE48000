"""룰북 v3.8.1(docs/RULEBOOK_v3.8.1.pdf) + 결정 D1~D4(docs/DECISIONS_2026-11-04.md)의 예시를 그대로 옮긴 정책 테스트.

룰북을 바꾸면 이 파일도 같이 바꾼다. 값은 전부 룰북에 실린 가짜 값이다.
"""
import pytest

from pixelclean.detect.pipeline import detect
from pixelclean.schema import AUX_TYPES


def spans(text: str, **kw):
    return [(text[sp.start:sp.end], sp) for sp in detect([text], mode="full", **kw)]


def masked(text: str, **kw) -> list[str]:
    return [v for v, sp in spans(text, **kw) if sp.type not in AUX_TYPES]


# ---- D1: user:pw@가 든 URL은 전체, 키=값은 값만 ----

@pytest.mark.parametrize("text,url", [
    ("postgres://app:Qw8!@prod-db:5432/app", None),
    ("https://admin:Qw8!@jenkins.acme.io/job", None),
    ("ftp://deploy:Qw8!x9@files.acme.io/upload", None),   # '@files.acme.io'가 이메일로 따로 잡히면 안 된다
    ("redis://:Qw8!xT92pzab@cache:6379/0", None),          # 사용자명 없는 형식
    ("DATABASE_URL=postgres://app:Qw8!@prod-db:5432/app", "postgres://app:Qw8!@prod-db:5432/app"),   # 키는 빼고 URL만
])
def test_d1_credential_url_is_masked_whole(text, url):
    got = [(v, sp.type) for v, sp in spans(text) if sp.type not in AUX_TYPES]
    assert got == [(url or text, "connection_string")], got


@pytest.mark.parametrize("text,value", [
    ("jdbc:mysql://db/app?user=root&password=Qw8!", "Qw8!"),
    ("Server=db;User Id=sa;Password=Qw8!;", "Qw8!"),
])
def test_d1_key_value_masks_value_only(text, value):
    got = [(v, sp.type) for v, sp in spans(text) if sp.type not in AUX_TYPES]
    assert got == [(value, "connection_string")], got


# ---- D2: 단어형 비밀번호는 로컬·예시 호스트일 때만 예시값, 호스트가 없으면 가림 ----

@pytest.mark.parametrize("text", [
    "postgres://user:<password>@prod-db",        # 템플릿 표시는 호스트와 무관하게 예시값
    "postgres://user:password@localhost",
    "postgres://user:password@db.example.com",
    "  https://user:pass@host:port/path  (example)",   # 호스트·포트 자리가 글자 그대로인 문서 예시
])
def test_d2_example_values_are_gray(text):
    assert masked(text) == [], masked(text)


@pytest.mark.parametrize("text,value", [
    ("postgres://root:admin@prod-db.internal", "postgres://root:admin@prod-db.internal"),   # 운영 호스트
    ("mysql://root:changeme@10.0.3.12/app", "mysql://root:changeme@10.0.3.12/app"),         # 사설 IP도 운영
    ("postgres://postgres:postgres@db:5432", "postgres://postgres:postgres@db:5432"),       # compose 서비스명
    ("DB_PASSWORD=admin", "admin"),                                                          # 호스트 없음
    ("DB_PASSWORD=1234", "1234"),
    ("DB_PASSWORD=password", "password"),            # 단어형 password도 호스트가 없으면 가림 (환경변수 키는 변수 참조가 아니다)
    ("password: password", "password"),              # YAML·설정 줄 — 값이 키워드와 같아도 글자 그대로
    ("  - password: password", "password"),
    ("password: administrator", "administrator"),   # v3.8까지는 사전 단어라 후보에서 뺐다(test_structural) — D2로 가림
    ("MYSQL_ROOT_PASSWORD: changeme", "changeme"),   # D2가 직접 든 약한 단어
    ('password = "admin"', "admin"),                 # 코드라도 따옴표로 적어 둔 값은 리터럴
])
def test_d2_weak_password_on_real_host_or_no_host_is_masked(text, value):
    assert masked(text) == [value], masked(text)


@pytest.mark.parametrize("text", [
    "password: true",
    "password: required",
    "password = None",
    "password: string",
    "The password is invalid.",
    # 코드의 변수·식은 '적어 둔 값'이 아니다 — 약한 값 후보·D3 구제 둘 다 리터럴일 때만 (시크릿 없는 코드 오탐, 2026-11-06)
    "    password = username",
    "    conn = connect(host, password=passwd)",
    "    password = kwargs[name]",
    "    auth = (user, password)",
    "    connect(password=password)",                # 변수 전달
    "{ password: password }",                        # JS 객체에 변수 전달
    "  password: password,",                         # 여러 줄 객체 리터럴의 한 줄
    'creds = {"password": password}',
])
def test_d2_non_values_in_password_slot_are_not_masked(text):
    assert masked(text) == [], masked(text)


# OCR이 키를 틀린 꼴 — 렌더한 화면을 실제 OCR에 넣어 나온 그대로 (2026-11-06)
@pytest.mark.parametrize("text,value", [
    ("MYSQL_ROOT PASSwoRD=changeme", "changeme"),    # `_`→공백, 소문자 섞임
    ("DB PASSwORD=admin", "admin"),
    ("DB_PASSwORD=admin", "admin"),                   # camelCase로 자르면 passw·ord
    ("REDIS PASSW0RD=1234", "1234"),                  # O→0
    ("postgres://postgres:postgres0db:5432/postgres", "postgres://postgres:postgres0db:5432/postgres"),   # '@'→'0', 점 없는 호스트
])
def test_d2_weak_password_survives_ocr_errors_in_key(text, value):
    assert masked(text) == [value], masked(text)


@pytest.mark.parametrize("text", [
    "Password = admin",                               # 대문자 키가 아니다 (코드 할당)
    "redis://cache:6379/0",
    "mongodb://h1:27017,hostb:27017/app",             # 다중 호스트 — '사용자:X:포트'가 아니다
    "postgres://db:5432/app",
    "DATABASE_URL=postgresql://user:passwordalocalhost:5432/app",   # '@'→'a'여도 로컬 호스트의 단어형 값은 예시값
])
def test_d2_ocr_tolerance_does_not_mask_non_credentials(text):
    assert masked(text) == [], masked(text)


# ---- D3: 비밀번호 자리를 판별기가 확률만 보고 내렸으면 가리되 "확인 필요" ----

def test_d3_probability_downgrade_in_password_slot_is_masked_for_review():
    got = [(v, sp.type, sp.reason) for v, sp in spans("password: mypassword99") if sp.type not in AUX_TYPES]
    assert got == [("mypassword99", "password", "needs_review")], got


def test_d3_template_stays_gray():
    assert masked("password: ${DB_PASSWORD}") == []


# ---- D4: 문서 공유 링크는 안 가리고 근거 "공유 링크"로 표시 ----

@pytest.mark.parametrize("link", [
    "https://docs.google.com/document/d/1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789/edit?usp=sharing",
    "https://drive.google.com/drive/folders/1AbCdEfGhIjKlMnOpQrStUvWx",
    "https://docs.google.com/spreadsheets/d/1AbCdEfGhIjKlMnOpQrStUvWxYz012345/edit#gid=0",
])
def test_d4_share_link_is_gray_with_reason(link):
    text = f"회의록 {link}"
    got = spans(text)
    assert [v for v, sp in got if sp.type not in AUX_TYPES] == []
    assert [(v, sp.type) for v, sp in got if sp.reason == "share_link"] == [(link, "hash_or_id")], got


def test_d4_token_parameter_inside_share_link_is_still_masked():
    link = "https://docs.google.com/document/d/1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789/edit?usp=sharing&token=Zx9Qw8Er7Ty6Ui5Op4As"
    got = spans(link)
    assert [v for v, sp in got if sp.type not in AUX_TYPES] == ["Zx9Qw8Er7Ty6Ui5Op4As"], got
    assert any(sp.reason == "share_link" for _, sp in got)


@pytest.mark.parametrize("secret", [
    "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8",   # 공급자 규칙이 struct-url을 이긴다 — rule_id가 달라도 가린다
    "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dBjftJeZ4CVPmB92K27uhbUJU1p1r_wW1gFWFOEjXk",
])
def test_d4_provider_token_inside_share_link_is_still_masked(secret):
    link = f"https://docs.google.com/document/d/1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789/edit?access_token={secret}"
    got = spans(link)
    assert [v for v, sp in got if sp.type not in AUX_TYPES] == [secret], got
    assert any(sp.reason == "share_link" for _, sp in got)


# ---- 룰북 5절: 가리지도 표시하지도 않는 것 ----

def test_lone_hostname_is_not_masked():
    # 엔트로피가 후보로 올리면 판별기가 hash_or_id(회색)로 내린다 — 가리지는 않는다
    assert masked("prod-db-01.internal") == []


# ---- 룰북 7절: 개인정보는 확장 범위 — MVP 범위에서는 내지 않는다 ----

def test_pii_is_off_in_mvp_scope():
    text = "연락처 010-2345-6789, 메일 kim.dev@acme.co.kr"
    assert masked(text, scope="mvp") == []
    assert sorted(masked(text, scope="all")) == sorted(["010-2345-6789", "kim.dev@acme.co.kr"])


@pytest.mark.parametrize("text", ["PWD=/home/ubuntu/app", "pwd: /srv/app", "PWD=C:\\Users\\dev\\app", "PWD=~/work/api"])
def test_d3_does_not_rescue_working_directory_paths(text):
    # `env` 출력의 PWD는 작업 폴더다. 판별기가 내린 것을 D3가 비밀번호로 되살리면 터미널 화면마다 경로가 가려진다 (v3.8.2)
    assert masked(text) == []


def test_d3_still_rescues_literal_passwords_next_to_paths():
    assert masked("DB_PASSWORD=admin") == ["admin"]
    assert masked("password: 1234") == ["1234"]


def test_path_check_is_linear_time():
    # v3.8.2의 경로 정규식은 `/`로 시작하고 경로가 아닌 값에서 글자 하나마다 두 배씩 느려졌다(40자면 끝나지 않는다 — 서버가 멈춘다).
    # 26자면 옛 정규식은 몇 초, 고친 것은 마이크로초다
    import time
    from pixelclean.detect.rules.structural import _PATH_VALUE
    t0 = time.perf_counter()
    assert not _PATH_VALUE.fullmatch("/" + "AbCdEfGhIjKlMnOpQrStUvWxYz" + "+x")
    assert _PATH_VALUE.fullmatch("/usr/local/lib/python3.10/site-packages/some-package_name/")
    assert not _PATH_VALUE.fullmatch("/a//b")                     # 구분자가 겹치면 경로로 보지 않던 것도 그대로
    assert time.perf_counter() - t0 < 0.5
    # `/`로 시작하는 base64 비밀번호는 경로가 아니다 — 가린다
    value = "/AbCdEfGhIjKlMnOpQrStUvWxYz0123456789+x"
    assert masked(f"DB_PASSWORD={value}") == [value]


def test_d3_exempt_path_skips_keywordless_chat_candidates(monkeypatch):
    # 판별기가 예시값(p > 0.8)이라고 본 후보: 비밀번호 전용 자리(-p 플래그)는 가리되 확인 필요, 키워드 없는 대화 줄 후보는 내린다
    from pixelclean.detect import filter as stage2_mod
    from pixelclean.schema import Span
    monkeypatch.setattr(stage2_mod, "classify", lambda *a, **kw: (0.05, 0.9, 0.05))
    text = "Summer940!!"
    mk = lambda rid: Span(start=0, end=len(text), type="password", confidence=0.6, source="rule", rule_id=rid)
    flag, chat = stage2_mod.stage2(text, [mk("struct-flag")]), stage2_mod.stage2(text, [mk("ctx-chat")])
    assert (flag[0].type, flag[0].reason) == ("password", "needs_review")
    assert (chat[0].type, chat[0].reason) == ("placeholder", None)


def _block(*rows: str):
    from pixelclean.schema import Block, TextLine
    return [Block(lines=[TextLine(text=t, box=(0, 20 * i, 9.0 * len(t), 16)) for i, t in enumerate(rows)])]


def test_wrapped_tail_matched_by_pii_rule_is_masked_in_mvp_scope():
    # 줄바꿈된 접속 문자열의 꼬리 `pw@host`는 이메일 규칙에도 걸린다. mvp 범위에서는 이메일 스팬이 지워지므로
    # '이미 가려졌다'고 건너뛰면 비밀번호가 그대로 보인다 (v3.8.2)
    blocks = _block("DATABASE_URL=postgres://admin:", "Tiger1496x@prod-db.internal")
    got = [(blocks[0].text[sp.start:sp.end], sp.type) for sp in detect(blocks, scope="mvp") if sp.type not in AUX_TYPES]
    assert got == [("postgres://admin:", "connection_string"), ("Tiger1496x@prod-db.internal", "connection_string")], got


def test_wrapped_rejudge_uses_callers_preset(monkeypatch):
    from pixelclean.detect import pipeline
    seen = []
    real = pipeline.stage2

    def spy(text, spans, preset="balanced", *a, **kw):
        seen.append(preset)
        return real(text, spans, preset, *a, **kw)
    monkeypatch.setattr(pipeline, "stage2", spy)
    detect(_block("curl https://api.acme.io/v1/data?id=7&pas", "sword=Qw8zx21kLm&x=1"), preset="strict")
    assert seen and set(seen) == {"strict"}, seen
