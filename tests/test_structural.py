"""구조 기반 후보 생성기 — 값이 아니라 자리로 잡는다. 값은 전부 Fakes 난수."""
import pytest

from pixelclean.data.synth.fakes import Fakes
from pixelclean.detect.rules.structural import edit_distance, find_structural_candidates, match_keyword, slot_of

f = Fakes(seed=7)


def caught(text: str, value: str, typ: str | None = None) -> bool:
    s = text.index(value)
    return any(sp.start <= s and sp.end >= s + len(value) and (typ is None or sp.type == typ)
               for sp in find_structural_candidates(text))


def test_fuzzy_keyword_survives_ocr_errors():
    assert match_keyword("password") == "password"
    assert match_keyword("passw0rd") == "password"       # 0↔o 혼동은 거리 0
    assert match_keyword("Secrat") == "api_key"          # 거리 1
    assert match_keyword("T0KEN") == "token"
    assert match_keyword("DB_PASSWORD") == "password"    # 접미 복합어
    assert match_keyword("x-api-key") == "api_key"
    assert match_keyword("hey") is None                  # 짧은 단어는 퍼지 안 함
    assert match_keyword("bypass") is None               # pass 포함이지만 키워드 아님
    assert match_keyword("tokenizer") is None
    assert edit_distance("secret", "secrat", 2) == 1


@pytest.mark.parametrize("template,typ", [
    ("DB_PASS={}", "password"),
    ("export AWS_SECRET_ACCESS_KEY={}", "api_key"),
    ("  secret_key: {}", "api_key"),
    ("\"apiKey\": \"{}\",", "api_key"),
    ("Client Secret  {}", "api_key"),                    # UI 라벨: 공백 2개
    ("Access Token\t{}", "token"),
    ("Authorization: Bearer {}", "token"),
    ("$ mysql -u root -p{} -h 10.0.3.17", "password"),
    ("--token={} --verbose", "token"),
    ("curl https://api.x.com/v1?access_token={}&x=1", "token"),
    ("서버 비번 {} 이야 바꾸지 말고 써", "password"),
    ("임시 비밀번호는 {} 입니다", "password"),
    ("관리자 계정 admin / {} 로 들어가 보세요", "password"),
    ("PASSW0RD = {}", "password"),                      # OCR이 키워드를 틀려도
    # 아래는 2026-10-25 실제 화면 dev 미탐 형식 (값은 난수)
    ("localhost:5432:*:postgres:{}", "password"),        # .pgpass
    ("아 그거 admin/{}", "password"),
    ("관리자 페이지 계정은 admin {}", "password"),
    ("+ curl -iu deploy:{} https://nexus.internal/repository/raw/", "password"),
    ("$ docker login -u deploy -p {} registry.internal", "password"),
    ("$ redis-cli -h cache.svc -a {} ping", "password"),
    ("command: redis-server --requirepass {}", "password"),
    ("$ mysql -h db.internal -u root -p'{}' app", "password"),
    ("REGISTRY_PASSWORD {}", "password"),                # OCR이 칸 사이 공백을 하나로 줄였다
    ("the staging password is {} btw", "password"),
    ("adminPassword '{}'", "password"),
    ("<MASTER_PASSWORD>{}</MASTER_PASSWORD>", "password"),
    ("비번 {}임 ㅋㅋ 바꾸지마", "password"),               # 값에 붙은 조사
    ("DB 비번도 바뀌었나요? 예전 거 {} 로는 안 붙어요", "password"),
    ('비 밀 번 호:"{}",', "password"),                    # 터미널 전각 글자를 OCR이 띄움
])
def test_slots_catch_formless_values(template, typ):
    pw = f.password()
    assert caught(template.format(pw), pw, typ), template


def test_url_param_stops_at_ampersand():
    tok = f.bearer_token()
    text = f"GET /cb?token={tok}&state=abc"
    sp = next(s for s in find_structural_candidates(text) if s.type == "token")
    assert text[sp.start:sp.end] == tok


@pytest.mark.parametrize("text", [
    "API_KEY=YOUR_API_KEY_HERE",
    "password: ********",
    "secret: <your-secret>",
    "token = ${GITHUB_TOKEN}",
    "bypass=true",
    "password: administrator",       # 사전 단어 하나 — 문자 종류 1개
    "tokenizer: bert-base",
    "DEBUG = True",
    "채널: #alerts",
    "$ docker run -p 8080:80 nginx",                    # -p 포트
    "image: postgres:16-alpine",
    "root:x:0:0:root:/root:/bin/bash",
    "drwxr-xr-x  2 root admin 4096 Oct 25 10:12 logs",
    "deploy v1.2.3 to prod",
    "the password is required",
    "비밀번호 재설정은 https://id.example.com/reset2 에서",
])
def test_placeholders_and_plain_words_are_not_candidates(text):
    assert find_structural_candidates(text) == []


def test_slot_of_classifies_missed_spans():
    assert slot_of("DB_PASS=abc", 8) == "assign"
    assert slot_of("Client Secret  abc", 15) == "label"
    assert slot_of("mysql -pabc", 8) == "flag"
    assert slot_of("Bearer abc", 7) == "header"
    assert slot_of("https://u:abc@h", 10) == "url"
    assert slot_of("비번 abc", 3) == "korean"
    assert slot_of("admin / abc", 8) == "pair"


def test_sql_insert_password_column():
    a, b = f.password(), f.password()
    text = ("INSERT INTO users (id, username, password, role) VALUES\n"
            f"(1, 'admin', '{a}', 'owner'),\n(2, 'ops' '{b}' 'read');")   # 두 번째 행은 OCR이 쉼표를 흘림
    assert caught(text, a, "password") and caught(text, b, "password")
    assert not caught(text, "owner")
