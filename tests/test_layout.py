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
