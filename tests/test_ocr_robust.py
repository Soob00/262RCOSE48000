"""OCR이 만든 글자 변형·화면 잡동사니에 대한 회귀 테스트 (2026-10-27 실화면 dev와 이미지 변형 평가에서 나온 형식). 값은 Fakes 난수."""
import pytest

from pixelclean.blocks.merge import merge_lines
from pixelclean.data.synth.fakes import Fakes
from pixelclean.detect.pipeline import detect, normalize_ocr_text
from pixelclean.detect.rules import stage0
from pixelclean.detect.rules.structural import _strong_pw, find_layout_candidates
from pixelclean.schema import AUX_TYPES, SECRET_TYPES, TextLine

f = Fakes(seed=27)


def masked_text(text: str) -> list[str]:
    """detect(full)가 마스킹 대상으로 남긴 스팬 문자열들."""
    return [text[sp.start:sp.end] for sp in detect([text], mode="full", scope="all") if sp.type not in AUX_TYPES]


def covers(text: str, value: str) -> bool:
    s = text.index(value)
    return any(sp.type not in AUX_TYPES and sp.start <= s and sp.end >= s + len(value) for sp in detect([text], mode="full"))


def test_unicode_dash_and_quotes_are_normalized_length_preserving():
    t = "xoxb–1–2 “a” ‘b’ ×"
    assert normalize_ocr_text(t) == "xoxb-1-2 \"a\" 'b' x" and len(normalize_ocr_text(t)) == len(t)


def test_slack_token_with_en_dashes():
    tok = f.slack_token()
    assert covers("SLACK = " + tok.replace("-", "–"), tok.replace("-", "–"))


@pytest.mark.parametrize("template", [
    "DB 쪽은{c} 로 붙어 있습니다",              # 한글 바로 뒤 스킴 (\b 실패)
    "psql \"{c}\"",
])
def test_conn_string_after_hangul(template):
    conn = f.connection_string()
    assert covers(template.format(c=conn), conn)


def test_conn_string_with_ocr_spaces():
    user, pw = "ryanstone", "hello_517!!"
    t = f'psql "mysql://{user}:hello_517 !! @cache.svc:27017/app"'
    assert covers(t, "hello_517 !! @cache.svc")
    t2 = f"postgresql://{user}:{pw}@db. internal:5432/app"      # 호스트 '.' 뒤 OCR 공백
    assert covers(t2, "db. internal:5432/app")


def test_conn_scheme_ocr_drop():
    assert covers("mysq://dorothy12:tiger1535*@db.internal:5432/app", "tiger1535*")


def test_attached_p_flag_with_quotes():
    pw = f.password()
    assert covers(f"1767 mysql -h db.internal -u root-p'{pw}' app", pw)


@pytest.mark.parametrize("text,value", [
    ("sk_live PayjOUkmCCddjQWRelOieHZU 임시", "PayjOUkmCCddjQWRelOieHZU"),           # OCR이 '_'를 공백으로
    ("origin https://ghp.Ime5zczvyBae86zutfEYfLCvne4N7yYSB2Zu@github.com/acme/x", "Ime5zczvyBae86zutfEYfLCvne4N7yYSB2Zu"),
])
def test_provider_prefix_with_broken_separator(text, value):
    assert covers(text, value)


def test_wrapped_slack_token_with_double_dash():
    text = "토큰이거야\nxoxb--224909128665-6023976911999-\nSyySYhEqmVNEkaATIOQPTCwi"
    assert covers(text, "SyySYhEqmVNEkaATIOQPTCwi") and covers(text, "224909128665")


def test_url_basic_auth_when_ocr_reads_at_as_a():
    assert covers("index-url = https://deploy:Summer@547#apypi.internal/simple", "Summer@547#")


def test_ocr_quote_read_as_equals():
    assert covers("db_password \u201c \u2018Seou[869!!\u201d", "Seou[869!!")


def test_admin_space_pair_and_its_negatives():
    assert covers("admin winter@1475#", "winter@1475#")
    for neg in ("rootaweb-01:/srv/app#git log--oneline-3", "drwxr-xr-x  2 root admin 4096 Oct 25 logs",
                "devabox:~/app$ cat deploy/id_rsa"):
        assert masked_text(neg) == [], neg


def test_next_line_key_is_not_a_wrap_tail():
    key = f.aws_secret_key()
    text = f"aws_access_key_id = AKIA{'B' * 16}\naws_secret_access_key = {key}\nregion = ap-northeast-2\n1767 mysql -h db"
    got = masked_text(text)
    assert all("region" not in g and "1767" not in g and "aws_secret_access_key" not in g for g in got)


def test_cross_line_gitleaks_match_is_trimmed():
    tok = f.slack_token()
    text = f"SLACK_BOT_TOKEN={tok}\n17\nGITHUB TOKEN"
    assert all("17" not in g.split("\n", 1)[-1] and "GITHUB" not in g for g in masked_text(text))


@pytest.mark.parametrize("text", [
    "C i localhost:8765/2/settings.json",        # 주소창
    "index-url = https://pypi.internal/simple",
    "SENTRY_DSN: XXXXXXXX",
    "DATABASE_URL=postgresql://user:password@localhost:5432/app",   # 문서용 예시 자격증명
])
def test_screen_noise_is_not_masked(text):
    assert masked_text(text) == []


def test_conn_string_is_not_split_by_email_rule():
    conn = "redis://kaitlin26:Sarang254@cache.svc:3306/app"
    spans = [sp for sp in detect([conn], mode="full") if sp.type not in AUX_TYPES]
    assert [(sp.type, conn[sp.start:sp.end]) for sp in spans] == [("connection_string", conn)]


@pytest.mark.parametrize("v", ["psycopg2..connect", "1f5e6684-1", ".gitignore", "server.key", "build2", "v1.2.3-rc1"])
def test_strong_password_shape_excludes_code_and_ids(v):
    assert not _strong_pw(v)


def test_filename_is_not_a_label():
    cw, h = 9.0, 18.0
    lines = [TextLine(text="server.key", box=(0, 0, 10 * cw, h)), TextLine(text=".gitignore", box=(0, 2 * h, 10 * cw, h))]
    assert find_layout_candidates(merge_lines(lines)) == []


def test_pem_header_and_footer_are_not_masked():
    lines = f.private_key_lines()
    text = "\n".join(lines)
    spans = [sp for sp in stage0(text) if sp.type in SECRET_TYPES]
    assert spans and all("BEGIN" not in text[sp.start:sp.end] and "END" not in text[sp.start:sp.end] for sp in spans)


@pytest.mark.parametrize("text,value", [
    ("index-url = https://deploy:Summera547#apypi.internal/simple", "Summera547#"),       # '@' 둘 다 'a'로
    ("-운영 DB 접속: redis://sara83:summera1262#aprod-db.cluster.local:6379/app", "summera1262#"),
])
def test_all_at_signs_read_as_a(text, value):
    assert covers(text, value)


@pytest.mark.parametrize("text", ["https://example.com:8443/api", "redis://cache.svc:6379", "postgres://db.internal:5432/app"])
def test_host_port_urls_are_not_credentials(text):
    assert masked_text(text) == []


@pytest.mark.parametrize("text,value", [
    ("pw tkfkdgo2439 @", "tkfkdgo2439"),                                                  # 약어 키워드 + 공백 1칸
    ("결제 테스트 키 sk_live__N9U6Z\nGWDIvSJ49dkQHG3oCzN", "GWDIvSJ49dkQHG3oCzN"),        # 줄바꿈된 공급자 키
    ("--url Server=tcp:sql-prod.internal,1433;Database=app;User Id=sa;Password=Gar\nden9271!;Encrypt=True;", "den9271!"),
    ("10.0.3.17:5432::analytics:readonly:dragon_1668!", "dragon_1668!"),                  # OCR이 칸을 더 읽은 .pgpass
    (">> settings.DATABASES[\"default\"][\"PASSWORD\"]\n'aQMPua8#x*k'", "aQMPua8#x*k"),    # REPL 출력
    ("'sk-proj-ifMSyQD8MCz6it0JwwkA5De6kFxC75Woy JWbBhZZz6Q7Mud-'", "JWbBhZZz6Q7Mud-"),  # 키 중간 OCR 공백 + 닫는 따옴표
])
def test_wrapped_and_console_values(text, value):
    assert covers(text, value)


@pytest.mark.parametrize("text", ["pass the test suite", "pw reset link sent", ">> user.name\n'administrator'"])
def test_short_keyword_sentences_are_not_values(text):
    assert masked_text(text) == []


def test_provider_key_does_not_swallow_next_line_word():
    key = "sk_live_P4kSRASRpUweH3MXhYuzJhYF"
    for nxt in ("SENTRY_DSN: XXXXXXXX", "GITHUB_TOKEN=x", "4 set x=1"):
        got = masked_text(f"STRIPE_KEY={key}\n{nxt}")
        assert got and all("\n" not in g for g in got), got


# ---- v3.2 (잠금 테스트에서 찾은 일반 형식 — 사후 수정) ----
@pytest.mark.parametrize("text,value", [
    ("4 define( 'DB_PASSWORD', 'master@1114$');", "master@1114$"),                    # WordPress wp-config.php
    ('os.environ.setdefault("STRIPE_SECRET_KEY", "rk_live_9f8Xk2LmQp7Zt4Rw")', "rk_live_9f8Xk2LmQp7Zt4Rw"),
    ("- 아 o ㄷ admin 비 번 falcon-maple-72-orange", "falcon-maple-72-orange"),         # OCR이 띄운 한글 키워드
    ("- VPN 계 정: ops01 /orange-maple-95-harbor", "orange-maple-95-harbor"),
    ("아 그거 admin/seoul422", "seoul422"),
    ("DB 비번 바뀌었어요? 네 지금은gksrmf832입니다", "gksrmf832"),
])
def test_v32_formats(text, value):
    assert covers(text, value)


@pytest.mark.parametrize("text", [
    "integrity sha512-3q4bmpWKod+90mxQiZImm6vyro5F40NCO0yESwjviR5l==",
    "web-4210fb709d-xgni0        1/1     Running   0          2d",
    "scheduler-cde3c9375f-hp09z  1/1     Running   0          5h",
    "define( 'WP_DEBUG', false );",
    "오늘 배포는 build2023 으로 나갑니다",
])
def test_v32_negatives(text):
    assert masked_text(text) == []


def test_bracket_prompt_is_not_a_wrap_tail():
    key = "fyluPQMfZzGdO61/L5HXmdnQxtBCy4qSLF3GIGiW"
    got = masked_text(f"aws_secret_access_key = {key}\n[deployabuild-02 infra]$")
    assert got and all("deploy" not in g for g in got), got


# ---- v3.3 (v2 dev 새 도착분에서 찾은 버그) ----
@pytest.mark.parametrize("text,value", [
    ('7 curl -fsS "admin:$xaBwK65CJJE5" https://jenkins.internal/job/api/build', "$xaBwK65CJJE5"),   # $로 시작하는 비밀번호
    ('"SecretString":"{\\"username\\":\\"app\\", \\"password\\": \\"Busan@1346!!\\", \\"port\\": 5432}"', "Busan@1346!!"),
    ("4 운영 DB: amgp://jasonturner:winter_1711*@db.internal:5432/app", "winter_1711*"),        # OCR q→g
])
def test_v33_formats(text, value):
    assert covers(text, value)


@pytest.mark.parametrize("text", ["DB_PASSWORD=$DB_PASSWORD", "password: ${VAULT_DB_PASS}", "export TOKEN=$github_token"])
def test_env_references_stay_placeholders(text):
    assert masked_text(text) == []


# ---- v3.8: http(s) 밖의 URL 자격증명, 공개 테스트 카드 ----
def test_ftp_and_smb_url_credentials():
    assert covers('FTP_URL = "ftp://uploader:bluesky_761!@files.internal/incoming"', "bluesky_761!")
    assert covers("smbclient smb://backup:qwer1478!!@nas.internal/share -c 'ls'", "qwer1478!!")


def test_url_password_with_one_ocr_space():
    text = 'FTP__URL "ftp://uploader:busan 200#@files.internal/incoming"'
    s = text.index("busan")
    assert any(sp.start <= s and sp.end >= text.index("@files") for sp in detect([text], mode="full")
               if sp.type not in AUX_TYPES)


def test_public_test_card_is_not_masked_only_when_called_a_test():
    assert masked_text("테스트 카드 4111-1111-1111-1111 은 정상 승인") == []
    assert masked_text("sandbox card 4242 4242 4242 4242 works") == []
    assert masked_text("결제 카드 4242-4242-4242-4242 로 해 주세요") != []
