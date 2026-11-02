"""v3.4 (2026-10-28) 회귀 테스트 — v2 dev·test 실화면 미탐에서 나온 형식(OCR 잡음·줄바꿈·표). 값은 Fakes 난수 또는 손으로 친 가짜 값."""
import pytest

from pixelclean.blocks.merge import merge_lines
from pixelclean.data.synth.fakes import Fakes
from pixelclean.detect.pipeline import detect
from pixelclean.schema import AUX_TYPES, TextLine

f = Fakes(seed=34)
CW, H = 10.0, 20.0   # 글자 폭, 줄 높이 (px)


def masked_text(text: str) -> list[str]:
    return [text[sp.start:sp.end] for sp in detect([text], mode="full") if sp.type not in AUX_TYPES]


def covers(text: str, value: str) -> bool:
    s = text.index(value)
    return any(sp.type not in AUX_TYPES and sp.start <= s and sp.end >= s + len(value) for sp in detect([text], mode="full"))


def T(text: str, col: float, y: float) -> TextLine:
    """col: 글자 단위 x, y: 픽셀."""
    return TextLine(text=text, box=(col * CW, y, len(text) * CW, H))


def geo_masked(lines: list[TextLine]) -> list[str]:
    blocks = merge_lines(lines)
    return [blocks[sp.block].text[sp.start:sp.end] for sp in detect(blocks, mode="full") if sp.type not in AUX_TYPES]


def geo_covers(lines: list[TextLine], value: str) -> bool:
    return any(value in m for m in geo_masked(lines))


# ---- 한 줄 형식 ----
@pytest.mark.parametrize("text,value", [
    ("<MAX_WORKERS>8</MAX_WORKERS>\n<TRACE_ID>${DB_PASSWORD}</TRACE_ID>\n<PASSWORD>mkudFp#sIsp</PASSWORD>", "mkudFp#sIsp"),
    ("<MASTER_ PASSwoRD>Tiger1089!! </MASTER__PASSWORD>", "Tiger1089!!"),          # 태그 이름 속 OCR 공백
    ('"REDIS PASSWORD":• tigera587*"', "tigera587*"),                               # 여는 따옴표를 글머리 기호로
    ('"bearer": "ghp_x",\n"PASSWORD\' dmsgod1165a"', "dmsgod1165a"),                # `": "`를 따옴표+공백으로
    ('PAYMENT_SK: "884648fa091eb6ca89c8d501655fda6885009173490388a0c4f2d4d6cfa3a939"',
     "884648fa091eb6ca89c8d501655fda6885009173490388a0c4f2d4d6cfa3a939"),          # *_SK 복합 키
    ("→ backend git:(main) docker login -u deploy -p Dragon _657!! registry.internal", "Dragon _657!!"),
    ("pw Bluesky @1274$", "Bluesky @1274$"),
    ("TRACE_ID: 'changeme'\nREDIS AUTH: \"XBfhXINjys%U\",", "XBfhXINjys%U"),         # 해시에는 없는 기호
    ("새벽에 장애나면!redis://christinaduffy:seoul@229*@ prod-db.cluster.local:6379/app 직접", "seoul@229*@ prod-db"),
    ("+./scripts/migrate.sh --url mongodb+srv://abrock:Admin@1071*@cache.svc:27017/app", "Admin@1071*"),
    ('MoNG0_URI: "mysql://skinnerpeter :Master@1615!@cache.svc:5432/app', "Master@1615!"),
    ("DATABASE_URL=mysql://cohenmelissa:gksrmf_929 !! Q10.0.3.17:5432/app", "gksrmf_929 !! Q10.0.3.17"),
    ('PAYMENT SK: "SG.7ItVV-ENAjwLVdEnp-6frQ. jG0AOnGdw_ux53NQW2pj3NMSoq69c-D0Uz3BKo7ct5T"',
     "SG.7ItVV-ENAjwLVdEnp-6frQ. jG0AOnGdw_ux53NQW2pj3NMSoq69c-D0Uz3BKo7ct5T"),   # 점 뒤 OCR 공백
    ("배포 토큰(ghp_Ch9H4mqu6w44fYKwZUcHG2aM65j W3LnMJLuW)은 팀 공용입니다.", "ghp_Ch9H4mqu6w44fYKwZUcHG2aM65j W3LnMJLuW"),
    ("-스테이징비번: 5eoul672*(다음주에 바꿀 예정)", "5eoul672*"),
])
def test_v34_formats(text, value):
    assert covers(text, value), masked_text(text)


@pytest.mark.parametrize("lines,value", [
    (["ubuntu@ip-10-0-3-17:~/api$ cat ~/.pgpass", "10.0.3.17:5432:analytics:readonly:: qkqhd9855!"], "qkqhd9855!"),
    (["useradevbox:~/svc$ cat ~/.pgpass", "prod-db.cluster. local:.:5432:app:app:tjdnf4219!!"], "tjdnf4219!!"),
    (["replica.internal:.:5432:app:report: qkqhd8345"], "qkqhd8345"),
])
def test_pgpass_ocr_variants(lines, value):
    assert covers("\n".join(lines), value)


@pytest.mark.parametrize("text", [
    "zod@4.4.4 sha512-ecGLaDUoYw2RXR+f0pj0oqdX9skKh4K89R6lxXjZ=",                    # 패키지@버전은 이메일이 아니다
    "zod@6.9.2 :sha512-ZDd+UTKemXpsWgfBfLTM6d J9gV5upcUnwbP0zhRZ=",                   # OCR 공백으로 쪼개진 integrity
    'return make_client(token=sTAGING["token"], request_id="7cf02ab")',               # 코드 식
    "postgresql://user:password@localhost:5432/app",                                 # 문서 예시
])
def test_v34_negatives(text):
    assert masked_text(text) == []


def test_ado_net_password_stops_at_next_key():
    got = masked_text("Server=tcp:sql.internal,1433;Database=app;User ID=app_rw;Password=Gar9!xQ;Encrypt=True;")
    assert got and all("Encrypt" not in g for g in got), got


# ---- 좌표가 있는 화면 ----
def test_pipe_table_with_ocr_I_separators():
    rows = ["I id I username I password", "+----+----------+", "| 1 | admin |Qbu30qzsD^t#mB I owner |",
            "| 2 | batch |4mk!NVzKjE$Eye I service |", "| 3 | cs_lead | dkssud198#"]
    lines = [T(r, 0, i * 1.6 * H) for i, r in enumerate(rows)]
    got = geo_masked(lines)
    assert any("4mk!NVzKjE$Eye" in g for g in got) and any("dkssud198#" in g for g in got), got


def test_random_alpha_password_under_korean_header_with_garbled_row():
    lines = [T("비밀번호", 60, 0), T("$**N%ODyi jgR", 60, 3.5 * H), T("ehdtod4057", 60, 7 * H), T("VfNEGNpxRUF", 60, 10.5 * H)]
    got = geo_masked(lines)
    assert any("ehdtod4057" in g for g in got) and any("VfNEGNpxRUF" in g for g in got), got


def test_random_alpha_password_right_of_label():
    lines = [T("User", 0, 0), T("grafana", 30, 0), T("Password", 0, 3 * H), T("ugIBUZLqqapzGdW", 30, 3 * H)]
    assert geo_covers(lines, "ugIBUZLqqapzGdW")


def test_camel_case_word_under_password_label_is_not_masked():
    lines = [T("Password", 0, 0), T("GitHubActions", 30, 0)]
    assert geo_masked(lines) == []


def test_hanging_indent_wrap_with_check_icon():
    head = "SG.U_xGffe-SDBR9cuMIUYlQx.ik2objDrS_K5FG9S_uC-Yte6doboenHCP-"
    lines = [T("SENDGRID_API_KEY " + head + " √", 0, 0), T("c55ViCrmw", 17, 1.05 * H)]
    got = geo_masked(lines)
    assert any(head in g for g in got) and any("c55ViCrmw" in g for g in got), got


def test_chat_bubble_tail_before_korean():
    lines = [T("와이파이 말고 vpn 비번이 ocean-violet-88-pi", 0, 0), T("ano 맞아?", 0, 1.05 * H)]
    assert any(g.startswith("ano") for g in geo_masked(lines))


def test_rejoin_completes_provider_length():
    lines = [T("use this token: glpat-MgHtdJ8rIFiJT_kaJ", 0, 0), T("Ekl", 0, 1.05 * H)]
    assert "Ekl" in geo_masked(lines)


def test_rejoin_multi_line_jwt_after_bearer():
    jwt = f.jwt()
    a, b = 40, 120
    lines = [T("authorization:  Bearer " + jwt[:a], 0, 0), T(jwt[a:b], 0, 1.05 * H), T(jwt[b:], 0, 2.1 * H)]
    width = max(ln.box[2] for ln in lines[:2])
    lines[0] = TextLine(text=lines[0].text, box=(0, 0, width, H))
    lines[1] = TextLine(text=lines[1].text, box=(0, 1.05 * H, width, H))
    got = geo_masked(lines)
    assert any(jwt[:a] in g for g in got) and any(jwt[a:b] in g for g in got), got


def test_terminal_hard_wrap_word_like_tail_with_ocr_space():
    head = "- 디스 코드 봇 토큰: bpw3bAkIBJ30cYJUaH2Cc6V8.ZZ0h1P.yXGA5TuJ3Yiw"
    lines = [TextLine(text=head, box=(0, 0, 900, H)), TextLine(text="abeps EHN-fAMwxK", box=(0, 1.05 * H, 160, H)),
             TextLine(text="$ ls", box=(0, 3 * H, 40, H))]
    assert any("abeps EHN-fAMwxK" in g for g in geo_masked(lines))


def test_repl_output_in_another_block():
    lines = [T('settings.DATABASES["default"]["PASSwORD"]', 6, 0), T("'rocket-violet-41-falcon", 1, 1.5 * H)]
    assert geo_covers(lines, "rocket-violet-41-falcon")


# ---- 줄바꿈 잇기의 오탐 방지 ----
def test_line_number_after_full_line_is_not_a_tail():
    key = f.github_pat()
    lines = [T("8 GITHUB_TOKEN=" + key, 0, 0), T("9", 0, 1.05 * H)]
    assert "9" not in geo_masked(lines)


def test_next_label_after_password_is_not_a_tail():
    lines = [T("Password", 0, 0), T("dragon@1705", 0, 2 * H), T("Sentry DSN", 0, 3.1 * H)]
    got = geo_masked(lines)
    assert "dragon@1705" in got and all("Sentry" not in g for g in got), got


def test_complete_token_then_word_is_not_joined():
    tok = f.slack_token()
    lines = [T("API token  " + tok, 0, 0), T("changeme", 11, 1.05 * H)]
    assert all("changeme" not in g for g in geo_masked(lines))


def test_complete_conn_string_then_next_command():
    conn = "mongodb+srv://abrock:Admin@1071*@cache.svc:27017/app"
    lines = [T("+./scripts/migrate.sh --url " + conn, 0, 0), T("+curl -u deploy:qkqhd7205# https://nexus.internal/raw/", 0, 1.05 * H)]
    got = geo_masked(lines)
    assert all("+curl" not in g for g in got) and any(conn in g for g in got), got


# ---- v3.5·v3.6 (잠금 test·새 브라우저 화면에서 나온 형식) ----
@pytest.mark.parametrize("text,value", [
    ("DB 비번도 바뀌었나요? 예전 거 XewvubeeGVzfhqF 로는 안 붙어요", "XewvubeeGVzfhqF"),    # 숫자 없는 생성 비밀번호
    ("DB 비번도 바뀌었나요? 예전 거 KqQ$jg!Y%%^o로는 안 붙어요", "KqQ$jg!Y%%^o"),          # 기호 + 대소문자
    ("아 그거 admin/CCvDiXyvnxo", "CCvDiXyvnxo"),
    ('5 $env:user_pw:= "dmsgod6102"', "dmsgod6102"),                                      # PowerShell :=
    ("VPN 계정: ops01 bluesky _192#", "bluesky _192#"),
    ("8 PAT: XzkGylHy6tOJ1CmqCKHPJakm.hfr5SR.9w94u3hpBg338", "XzkGylHy6tOJ1CmqCKHPJakm"),
    ("SG. yD9OmjHoZEGzovjFa-dAlu. rKdYizviKY596H-52NMyPx2aEI_m0GhMK3eVc8EdkMy", "rKdYizviKY596H"),
    ('"api_key":"AIzaADhbr _5ysmP2EYEzF0ZCCOm9wvgywhka9Zv"', "AIzaADhbr _5ysmP2EYEzF0ZCCOm9wvgywhka9Zv"),
    ("6 Cs 비밀번 coffee203$", "coffee203$"),                                              # OCR이 '호'를 빠뜨림
    ("접속 주소: postgresq://julie39:coffee603@db.internal:5432/app", "coffee603"),
    ("mongodb+s rv://marshall:sarang244!@cache.svc:5432/app", "sarang244!"),
])
def test_v35_v36_formats(text, value):
    assert covers(text, value), masked_text(text)


@pytest.mark.parametrize("text", [
    "3 API_KEY_SAMPLE: a164f804037c1081dd7d11e538be925a2c9f1fcf",                       # 키 이름이 예시
    "export example_key=\"8e84679ea447ad38a449d34d4f11ac7a\"",
    '"ARN": "arn:aws:secretsmanager:ap-northeast-2:123456789012:secret:prod/app-ul0E8T",',
    "zoda2.14.9 sha512-?-rjzAvXrHyzLl9TMCqkPFEOV71r1ipss/Y6HDJRFe=",
    "배포10a9e81c 완료",
])
def test_v35_v36_negatives(text):
    assert masked_text(text) == []


def test_sql_tuples_in_separate_block():
    lines = [T("2 INSERT INTO users (id, username password, role) VALUES", 0, 0),
             T("(1) admin' 'NEw6lahsD9' 'owner'),", 10, 1.6 * H), T("(2, 'ops' 'hhFnLzUjqM' 'admin'),", 10, 3.2 * H)]
    got = geo_masked(lines)
    assert "NEw6lahsD9" in got and "hhFnLzUjqM" in got, got


def test_single_space_korean_table_header_and_dangling_wrap():
    # 실화면처럼 칸이 맞게: '비밀번호'와 값·꼬리가 같은 x(글자 18)에서 시작
    lines = [T("서버 용도 아이디 비밀번호", 8, 0), T("운영DB 결제 app pencil-garden-91-", 4, 1.8 * H),
             T("piano", 18, 2.85 * H), T("스테이징DB 테스트 stg wjdtls5663!", 3, 4.4 * H)]
    got = geo_masked(lines)
    assert any("pencil-garden-91-" in g for g in got) and "piano" in got and any("wjdtls5663!" in g for g in got), got


def test_shell_prompt_is_not_a_password_after_account_notes():
    lines = [T("# 운영 비번 정리", 0, 0), T("ubuntu@ip-10-0-3-17:~/api$", 0, 4 * H)]
    assert geo_masked(lines) == []
