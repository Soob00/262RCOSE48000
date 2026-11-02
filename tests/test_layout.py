"""2차원 자리: 라벨이 값의 위·왼쪽 칸에 있는 화면. 좌표가 있는 블록으로 검사한다. 값은 Fakes 난수."""
from pixelclean.blocks.merge import merge_lines
from pixelclean.data.synth.fakes import Fakes
from pixelclean.detect.pipeline import detect
from pixelclean.detect.rules.structural import find_layout_candidates
from pixelclean.schema import AUX_TYPES, TextLine

f = Fakes(seed=11)
CW, H = 9.0, 18.0   # 글자 폭, 줄 높이 (px)


def L(text: str, col: float, row: float) -> TextLine:
    """col·row는 글자·줄 단위 위치."""
    return TextLine(text=text, box=(col * CW, row * H * 2, len(text) * CW, H))


def masked(lines: list[TextLine], value: str) -> bool:
    blocks = merge_lines(lines)
    return any(sp.type not in AUX_TYPES and value in blocks[sp.block].text[sp.start:sp.end]
               for sp in detect(blocks, mode="full"))


def test_label_above_input():
    pw, hexkey = f.password(), f.generic_hex_key()
    lines = [L("SMTP Password", 0, 0), L(pw, 0, 1), L("Signing Secret", 0, 2), L(hexkey, 0, 3)]
    assert masked(lines, pw) and masked(lines, hexkey)


def test_table_header_column_values():
    a, b = f.generic_hex_key(), f.generic_hex_key()
    lines = [L("Environment", 0, 0), L("Client Secret", 20, 0), L("Production", 0, 1), L(a, 20, 1),
             L("Staging", 0, 2), L(b, 20, 2)]
    assert masked(lines, a) and masked(lines, b)


def test_left_label_cell():
    tok = f.github_pat()
    lines = [L("Personal access token", 0, 0), L(tok, 30, 0), L("Created by", 0, 1), L("ops-team", 30, 1)]
    assert masked(lines, tok)


def test_terminal_pipe_table_column():
    k1, k2 = f.stripe_key(), f.generic_hex_key()
    w = max(len(k1), len(k2))
    lines = [L(f" id | name    | {'api_key':<{w}} | created", 0, 0), L(f"  1 | billing | {k1:<{w}} | 2026-01-02", 0, 0.5),
             L(f"  2 | search  | {k2:<{w}} | 2026-03-04", 0, 1.0)]
    blocks = merge_lines(lines)
    assert len(blocks) == 1
    spans = find_layout_candidates(blocks)
    got = {blocks[0].text[s.start:s.end] for s in spans}
    assert {k1, k2} <= got


def test_plain_headers_are_not_labels():
    # 'Key'·'Value' 머리글, 커밋 해시 열은 후보가 아니다
    h = f.hash_or_id()
    lines = [L("Key", 0, 0), L("Value", 20, 0), L("BUILD_SHA", 0, 1), L(h, 20, 1), L("Commit", 0, 2), L(h, 0, 3)]
    assert find_layout_candidates(merge_lines(lines)) == []


def test_string_input_skips_layout():
    assert detect(["Client Secret", "abc123def456"], mode="full") == []


# ---- 화면 줄바꿈: 블록 경계를 넘어 좌표로 잇는다 ----
def test_wrapped_conn_tail_in_another_block():
    conn = f.connection_string()
    cut = len(conn) - 4
    # 아랫줄이 오른쪽으로 조금 들여써져 다른 블록이 되는 경우 (IDE 줄 번호 칸 등)
    lines = [L(f"DATABASE_URL={conn[:cut]}", 0, 0), TextLine(text=conn[cut:], box=(2 * CW, H * 1.1, 4 * CW, H))]
    blocks = merge_lines(lines)
    assert len(blocks) == 2
    spans = detect(blocks, mode="full")
    assert any(sp.block == 1 and blocks[1].text[sp.start:sp.end] == conn[cut:] for sp in spans)


def test_conn_scheme_cut_at_line_end():
    conn = f.connection_string()
    scheme, rest = conn.split("://", 1)
    width = (len(rest) + 8) * CW   # 말풍선 폭: 윗줄은 폭을 꽉 채워 줄바꿈됐다
    lines = [TextLine(text=f"접속은 {scheme}:/", box=(0, 0, width, H)),
             TextLine(text=f"/{rest} 로 하면 돼", box=(0, H * 1.1, width - 2 * CW, H))]
    blocks = merge_lines(lines)
    spans = [sp for sp in detect(blocks, mode="full") if sp.type == "connection_string"]
    text = "".join(blocks[sp.block].text[sp.start:sp.end] for sp in sorted(spans, key=lambda s: (s.block, s.start)))
    assert rest.split("@")[0] in text


def test_table_rows_are_not_joined_as_wrap():
    a = f.generic_hex_key()
    lines = [L("Client Secret", 20, 0), L("Staging", 0, 1), L(a, 20, 1), L("Local", 0, 1.6), L("n/a", 20, 1.6)]
    blocks = merge_lines(lines)
    assert not any(sp.rule_id == "wrap-line" for sp in detect(blocks, mode="full"))


def test_yaml_keys_and_line_numbers_are_not_layout_or_wrap():
    # 합성 IDE 화면에서 나온 오탐: 'kind: Secret' 아래 YAML 키, 줄 번호를 줄바꿈 꼬리로
    k = f.generic_hex_key()
    lines = [L("kind: Secret", 0, 0), L("stringData:", 0, 0.6), L(f"12  API_KEY={k}", 0, 1.2), L("13  DEBUG=true", 0, 1.8)]
    blocks = merge_lines(lines)
    spans = detect(blocks, mode="full")
    assert not any((sp.rule_id or "").startswith(("layout-", "wrap-")) for sp in spans)


# ---- 이웃 블록 문맥·표 머리글 x 열 ----
def test_chat_answer_in_next_bubble():
    # 키워드는 앞 말풍선, 값은 다음 말풍선 (블록이 다르다)
    pw = f.password() + "#"
    lines = [L("지훈 오전 10:12", 0, 0), L("DB 비번도 바뀌었나요?", 0, 0.6),
             L("서연 오전 10:13", 0, 2.0), L(f"네 지금은 {pw}입니다.", 0, 2.6)]
    assert len(merge_lines(lines)) == 2
    assert masked(lines, pw)


def test_neighbor_keyword_needs_strong_value_and_proximity():
    # 이웃에 '비밀번호'가 있어도 평범한 식별자(build2)·멀리 떨어진 블록의 값은 올리지 않는다
    pw = f.password() + "!"
    lines = [L("비밀번호 정책 안내", 0, 0), L("build2 release3", 0, 2.0), L(pw, 0, 12)]
    blocks = merge_lines(lines)
    assert not any(sp.rule_id == "ctx-neighbor" for sp in detect(blocks, mode="full"))


def test_terminal_table_header_column_across_blocks():
    # OCR이 '|'를 흘리고 password 열 값만 따로 블록이 된 mysql 표
    a, b = f.password() + "!", f.password() + "#"
    lines = [L("| id | username  password", 0, 0), L("| 1 | report", 0, 0.6), L(a, 17, 0.6),
             L("| 2 | admin", 0, 1.2), L(b, 17, 1.2)]
    assert masked(lines, a) and masked(lines, b)


# ---- v3.7 ctx-chat: 대화 줄에서는 키워드 없이도 비밀번호 모양 값 (코드 줄에는 켜지지 않는다) ----

def _chat_rule_ids(lines: list[TextLine]) -> list[str]:
    blocks = merge_lines(lines)
    return [blocks[sp.block].text[sp.start:sp.end] for sp in detect(blocks, mode="full") if sp.rule_id == "ctx-chat"]


def test_chat_lone_value_bubble_without_keyword():
    pw = f.password() + "!"
    lines = [L("오늘 배포 몇 시에 해요?", 0, 0), L(pw, 30, 1), L("네 알겠습니다 감사합니다", 0, 2)]
    assert masked(lines, pw)


def test_chat_sentence_with_glued_value_without_keyword():
    pw = f.password() + "#"
    lines = [L(f"이거 {pw}로 들어가면 돼요", 0, 0)]
    assert masked(lines, pw)


def test_code_lone_tokens_are_not_chat():
    lines = [L("def load():", 0, 0), L("load_pt2", 4, 1), L("0xFBF0", 4, 2), L("us-east-1a", 4, 3), L("return x", 4, 4)]
    assert _chat_rule_ids(lines) == []


def test_korean_code_comment_does_not_make_chat():
    # `#`로 시작하는 한글 주석은 대화 문장이 아니다 → 옆 줄의 리전 이름을 비밀번호로 올리지 않는다
    lines = [L("# 배포 리전 목록", 0, 0), L("us-east-1a", 0, 1), L("# 백업 리전", 0, 2)]
    assert _chat_rule_ids(lines) == []


def test_korean_sentence_ids_and_emails_are_not_passwords():
    lines = [L("제 메일은 noir456@naver.com 이에요", 0, 0), L("키는 167cm 정도예요", 0, 1), L("아이디 silverlining 입니다", 0, 2)]
    assert _chat_rule_ids(lines) == []


def test_chat_rule_ignores_glued_punctuation_and_hash_prefix():
    # OCR이 문장 끝 '?'를 다음 단어에 붙여 읽은 커밋 해시·아이디, 한글에 붙은 해시 접두어는 비밀번호가 아니다 (v2 dev 오탐)
    lines = [L("이 커밋 맞죠?64cb6ae9-d", 0, 0), L("우리 동아리 공용 아이디 알지?serenity73으로 들어와", 0, 1), L("배포sha256:d", 0, 2)]
    assert _chat_rule_ids(lines) == []


# ---- v3.8 ctx-answer: 비밀번호 질문 바로 뒤의 값 말풍선 (소문자+숫자) ----
def _bubble(text: str, x: float, row: float) -> TextLine:
    return TextLine(text=text, box=(x, row * H * 2.2, len(text) * CW, H))


def test_lowercase_pw_answer_after_question_bubble():
    pw = "panda7137"
    lines = [_bubble("와이파이 비번 뭐였지?", 60, 0), _bubble(pw, 420, 1), _bubble("ㄳㄳ", 60, 2)]
    assert masked(lines, pw)


def test_lowercase_pw_answer_two_bubbles_below_english_question():
    pw = "ocean4264"
    lines = [_bubble("what's the pw for the jump host", 60, 0), _bubble("the new one", 60, 1), _bubble(pw, 60, 2)]
    assert masked(lines, pw)


def test_lone_id_without_password_question_is_not_masked():
    lines = [_bubble("깃허브 초대 보냈어?", 60, 0), _bubble("genesis602", 420, 1)]
    assert not masked(lines, "genesis602")


def test_name_sentences_in_chat_are_not_passwords():
    lines = [_bubble("ㅇㅋ 보냈어 레포 이름 team-api2024", 420, 0), _bubble("카페 와이파이는 KT_GiGA_5G_2F", 60, 1)]
    assert not masked(lines, "team-api2024") and not masked(lines, "KT_GiGA_5G_2F")


def test_password_sentence_still_masks_even_with_wifi_word():
    pw = "Summer2024!!"
    assert masked([_bubble(f"와이파이 비번 {pw} 이야", 60, 0)], pw)


def test_uuid_fragment_after_password_mention_is_not_an_answer():
    # 표 열 규칙(layout-colx)은 라벨 아래 값을 따로 잡는다 — 여기서는 ctx-answer만 본다 (v2 dev browser_083 오탐)
    from pixelclean.detect.rules.structural import find_chat_answer_candidates
    blocks = merge_lines([_bubble("비밀번호 재설정 링크를 보냈습니다", 60, 0), _bubble("bfed9cb9-bc7", 400, 1)])
    assert find_chat_answer_candidates(blocks) == []
