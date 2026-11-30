"""rules-v3.9: 비밀번호 전용 자리의 약한 값, 드라이버가 붙은 접속 문자열, 표의 비밀번호 열, 좁은 화면의 PEM·접속 문자열 줄바꿈.

레드팀 평가(docs/REPORT_2026-11-30.md)의 집계에서 드러난 약점 유형을 직접 만든 화면(scripts/make_devset_v39.py)으로 재현해 고친 것이다.
값은 전부 지어낸 가짜다.
"""
import pytest

from pixelclean.detect.pipeline import detect
from pixelclean.detect.rules import find_pem_across_blocks
from pixelclean.schema import AUX_TYPES, Block, TextLine


def masked(text: str, **kw) -> list[str]:
    return [text[sp.start:sp.end] for sp in detect([text], mode="full", **kw) if sp.type not in AUX_TYPES]


def screen(*rows: tuple[str, float, float]) -> list[Block]:
    """(글자, x, y) 줄들 — 줄마다 블록 하나. 글자 폭 9, 줄 높이 16."""
    return [Block(lines=[TextLine(text=t, box=(x, y, 9.0 * len(t), 16.0))]) for t, x, y in rows]


def masked_on(blocks: list[Block], **kw) -> list[str]:
    return sorted(blocks[sp.block].text[sp.start:sp.end] for sp in detect(blocks, mode="full", **kw) if sp.type not in AUX_TYPES)


# ---- 접속 문자열: SQLAlchemy식 드라이버 접미사 ----

@pytest.mark.parametrize("url", [
    "postgresql+psycopg2://svc:Tiger_49x@db.acme.io:5432/app",
    "mysql+pymysql://admin:qwer_729!!@10.0.2.87:3306/orders?sslmode=require",
])
def test_driver_suffixed_connection_string_is_masked_whole(url):
    assert masked(f'engine = create_engine("{url}")') == [url]


# ---- 비밀번호 전용 자리의 약한 값 ----

@pytest.mark.parametrize("text,want", [
    ("비번 1234", ["1234"]),
    ("비밀번호는 089613 입니다", ["089613"]),
    ("노션: 팀 계정(비번 3118)", ["3118"]),                       # 짝 없는 닫는 괄호는 값이 아니다
    ("사무실 wifi 비번 ej4n", ["ej4n"]),
    ("비밀번호 2024년에 바꿈", []),                               # 단위가 붙은 수
    ("비밀번호 90일마다 변경", []),
    ("비밀번호 reset 방법 안내", []),                             # 숫자·기호 없는 영어 단어
])
def test_weak_value_right_after_korean_password_keyword(text, want):
    assert masked(text) == want


@pytest.mark.parametrize("text,want", [
    ("mysql -u root -padmin -h prod-db.internal", ["admin"]),
    ("mysql -u app -p'0691' orders", ["0691"]),
    ("sshpass -p 'pixel9683' ssh deploy@10.0.3.17 'systemctl restart api'", ["pixel9683"]),
    ("mysqldump --user=backup --password=letmein orders > o.sql", ["letmein"]),
    ("redis-cli -h cache.internal -a admin123 ping", ["admin123"]),
    ("mysql -u root -p mydb", []),                                # 띄어 쓴 -p 뒤 글자뿐인 단어는 DB 이름일 수 있다
    ("psql -h db.internal -p 5432 -U app", []),                   # psql의 -p는 포트
    ("docker login -u ci --password-stdin registry.acme.io", []),
])
def test_weak_value_in_login_command_flags(text, want):
    assert masked(text) == want


@pytest.mark.parametrize("text,want", [
    ("관리자페이지admin/8882", ["8882"]),                          # OCR이 공백을 지워 한글에 붙은 계정명
    ("관리자 페이지 admin / changeit", ["changeit"]),
    ("깃랩: jieun / Ncluyg&#Rv", ["Ncluyg&#Rv"]),                 # 목록에 없는 계정명 — 한글 메모 줄, 슬래시 옆 공백, 뚜렷한 값
    ("http://localhost/admin/2024/report", []),
    ("입력 / 출력 형식은 input / output 입니다", []),
])
def test_account_slash_password_pairs(text, want):
    assert masked(text) == want


# ---- 표의 비밀번호 열 ----

def test_password_column_under_single_spaced_english_header():
    # OCR은 열 사이 넓은 간격을 공백 하나로, 한 행의 칸들을 한 줄로 읽는다
    # 값이 열 x에 오도록 줄을 칸 단위로 쪼갠다
    blocks = screen(("id username password role", 0, 0), ("1 minsu.kim", 0, 24), ("letmein", 108, 24), ("admin", 198, 24),
                    ("2 jieun", 0, 48), ("39208528", 108, 48), ("viewer", 198, 48))
    assert masked_on(blocks) == ["39208528", "letmein"]


def test_header_stop_words_keep_prose_from_becoming_a_table_header():
    blocks = screen(("Reset your password now", 0, 0), ("Enter", 0, 24), ("the code 482913", 99, 24))
    assert masked_on(blocks) == []


def test_split_header_cells_use_the_label_x_range():
    # 머리글 칸이 칸마다 따로 읽힌 표: `pw` 칸 아래, 행은 한 줄로 읽힘
    blocks = screen(("id name", 0, 0), ("pw", 108, 0), ("team", 300, 0),
                    ("1 minsu.kim dnflwlq843!", 0, 24), ("infra", 300, 24),
                    ("2 minsu.kim changeit", 0, 48), ("infra", 300, 48))
    assert masked_on(blocks) == ["changeit", "dnflwlq843!"]


def test_weak_value_beside_a_short_password_label_only():
    assert masked_on(screen(("pass", 0, 0), ("089613", 120, 0))) == ["089613"]
    # 머리글 줄(`서비스 아이디 비밀번호`) 아래 첫 칸은 비밀번호가 아니다
    assert masked_on(screen(("서비스 아이디 비밀번호", 0, 0), ("aws-console", 0, 24))) == []


def test_api_docs_parameter_label_with_type_word():
    assert masked_on(screen(("password string", 0, 0), ("Gksrmf2024!", 300, 0))) == ["Gksrmf2024!"]


# ---- 대화: 질문에 대한 답 ----

def test_answer_bubble_accepts_digits_but_not_usernames():
    assert masked_on(screen(("젠킨스 비밀번호 뭐였죠?", 0, 0), ("161281", 400, 40))) == ["161281"]
    assert masked_on(screen(("젠킨스 비밀번호 뭐였죠?", 0, 0), ("OaLkfVsNF%o", 400, 40))) == ["OaLkfVsNF%o"]
    # 사전 단어 하나뿐인 줄은 받지 않는다 — 폼의 아이디 칸 값(`admin`)이 혼자 한 줄일 때가 많다(v2 dev browser_048·132)
    assert masked_on(screen(("젠킨스 비밀번호 뭐였죠?", 0, 0), ("admin", 400, 40))) == []


# ---- 줄바꿈 ----

def test_pem_tail_fragments_between_body_lines_are_masked():
    texts = ["-----BEGIN EC PRIVATE KEY-----",
             "uUDPcJcFP8IvA1wGRNeQ1f1Uvd34ygUM1if7DeiKJ17V99\nDj211mMs7M\nmIO54+UZD3IBgiEEcMqPWgFS2HFksWNep/XBvfjzyTRP37",
             "==\n-----END EC PRIVATE KEY-----", "README\nDockerfile"]
    got = [(sp.block, texts[sp.block][sp.start:sp.end]) for sp in find_pem_across_blocks(texts)]
    assert (1, "Dj211mMs7M") in got and (2, "==") in got
    assert not [g for g in got if g[0] == 3]                       # 끝난 뒤의 파일 이름


def test_keyword_split_by_hard_wrap_is_rejoined():
    # 터미널 하드랩: `--from-literal=passw` ↵ `ord=Tiger_49x --from-literal=username=app`
    top = "ubuntu@ip-10-0-3-17:~/api$ kubectl create secret generic db --from-literal=passw"
    blocks = [Block(lines=[TextLine(text=top, box=(0, 0, 9.0 * len(top), 16.0)),
                           TextLine(text="ord=Tiger_49x --from-literal=username=app", box=(0, 20, 9.0 * 41, 16.0))])]
    assert "Tiger_49x" in masked_on(blocks)


def test_ocr_macron_dash_is_normalized():
    assert masked("sshpass ¯p 'Tiger_49x!' ssh deploy@10.0.3.17") == ["Tiger_49x!"]
