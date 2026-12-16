"""박스 id·span_id(server/span_ids.py): 한 값에서 나온 박스는 같은 span_id — 프론트는 이 단위로 켜고 끈다(계약 2절).
박스 자체(좌표·타입·순서)는 blocks.backmap.spans_to_boxes와 같아야 한다 — 가림 결과를 바꾸지 않는다."""
from pixelclean.blocks.backmap import spans_to_boxes
from pixelclean.blocks.merge import merge_lines
from pixelclean.data.synth.fakes import Fakes
from pixelclean.detect.pipeline import detect
from pixelclean.schema import Block, Span, TextLine
from pixelclean.server.span_ids import boxes_with_ids

SIZE = (1200, 800)


def block(texts, y0=20, lh=30, h=18, x=20) -> Block:
    return Block(lines=[TextLine(text=t, box=(x, y0 + i * lh, len(t) * 9, h)) for i, t in enumerate(texts)])


def span(blk: Block, b: int, start: int, end: int, typ: str) -> Span:
    return Span(block=b, start=start, end=end, type=typ, confidence=0.9)


def ids(blocks, spans):
    out = boxes_with_ids(blocks, spans, SIZE)
    strip = lambda bs: [x.model_dump(exclude={"id", "span_id"}) for x in bs]
    assert strip(out) == strip(spans_to_boxes(blocks, spans, SIZE))   # 박스는 그대로, 번호만 붙는다
    assert [b.id for b in out] == [f"b{i}" for i in range(len(out))]
    return [b.span_id for b in out]


def test_a_wrapped_value_is_one_group():
    blk = block(["Authorization: Bearer eyJhbGciOiJIUzI1NiJ9", "eyJzdWIiOiIxMjM0NTY3ODkwIn0", "SflKxwRJSMeKKF2QT4fw"])
    start = blk.text.index("eyJ")
    assert ids([blk], [span(blk, 0, start, len(blk.text), "token")]) == ["s0", "s0", "s0"]


def test_separate_values_are_separate_groups():
    blk = block(["A=ghp_aaaaaaaaaaaaaaaa B=xoxb-bbbbbbbbbbbbbbbb", "DB_PASSWORD=Qz7kP3xkP3x"])
    t = blk.text
    spans = [span(blk, 0, t.index("ghp_"), t.index(" B="), "token"), span(blk, 0, t.index("xoxb"), t.index("\n"), "token"),
             span(blk, 0, t.index("Qz7"), len(t), "password")]
    assert ids([blk], spans) == ["s0", "s1", "s2"]


def test_different_values_stay_separate_even_when_their_boxes_touch():
    """프론트는 span_id 단위로 켜고 끈다 — 다른 값을 한 묶음으로 잘못 묶으면 오탐 하나를 끌 때 진짜 시크릿도 같이 풀려 그대로
    내보내진다. 줄 간격 = 줄 높이(여백을 더한 박스가 위아래로 겹친다), 한 줄의 `a:b`(좌우로 겹친다) 모두 따로다."""
    blk = block(["TOKEN=ghp_aaaaaaaaaaaaaaaaaaaa", "PASSWORD=Qz7kP3xkP3xkP3x"], lh=20, h=20)
    t = blk.text
    spans = [span(blk, 0, t.index("ghp_"), t.index("\n"), "token"), span(blk, 0, t.index("Qz7"), len(t), "password")]
    boxes = spans_to_boxes([blk], spans, SIZE)
    assert boxes[0].box[1] + boxes[0].box[3] > boxes[1].box[1]   # 정말 겹치는 경우다
    assert ids([blk], spans) == ["s0", "s1"]
    pair = block(["ghp_aaaaaaaaaaaaaaaa:ghp_bbbbbbbbbbbbbbbb"])
    t = pair.text
    assert ids([pair], [span(pair, 0, 0, t.index(":"), "token"), span(pair, 0, t.index(":") + 1, len(t), "token")]) \
        == ["s0", "s1"]


def test_a_private_key_split_into_blocks_whose_boxes_touch_is_one_group():
    """틈이 없어 영역 박스가 생기지 않아도, 서로 겹치는 개인 키 박스는 한 묶음이다(블록이 PEM 중간에서 나뉜 경우)."""
    top = block(["MIIEowIBAAKCAQEAx1", "AbCdEfGhIjKlMnOpQr"], lh=20, h=20)
    bottom = block(["StUvWxYz0123456789", "q1w2e3r4t5y6u7i8o9"], y0=60, lh=20, h=20)
    spans = [span(top, 0, 0, len(top.text), "private_key"), span(bottom, 1, 0, len(bottom.text), "private_key")]
    assert len(spans_to_boxes([top, bottom], spans, SIZE)) == 4   # 줄 박스뿐(영역 박스 없음)
    assert ids([top, bottom], spans) == ["s0"] * 4


def test_a_private_key_and_its_gap_boxes_are_one_group():
    body = ["MIIEowIBAAKCAQEAx1", "AbCdEfGhIjKlMnOpQr", "StUvWxYz0123456789", "q1w2e3r4t5y6u7i8o9"]
    blk = block(["-----BEGIN RSA PRIVATE KEY-----", *body, "-----END RSA PRIVATE KEY-----"])
    start = blk.text.index(body[0])
    spans = [span(blk, 0, start, start + len("\n".join(body)), "private_key")]
    assert len(spans_to_boxes([blk], spans, SIZE)) > len(body)   # 줄 사이 틈을 덮는 영역 박스가 붙는 경우다
    assert set(ids([blk], spans)) == {"s0"}


def test_a_private_key_split_into_two_blocks_is_one_group():
    """OCR 블록이 PEM 중간에서 나뉘어도 영역 박스가 두 스팬을 잇는다 — 한쪽만 다시 켜는 사고를 막는다."""
    top, bottom = block(["MIIEowIBAAKCAQEAx1", "AbCdEfGhIjKlMnOpQr"]), block(["StUvWxYz0123456789", "q1w2e3r4t5y6u7i8o9"], y0=80)
    spans = [span(top, 0, 0, len(top.text), "private_key"), span(bottom, 1, 0, len(bottom.text), "private_key")]
    assert set(ids([top, bottom], spans)) == {"s0"}


def test_two_private_keys_far_apart_stay_separate():
    top, far = block(["MIIEowIBAAKCAQEAx1", "AbCdEfGhIjKlMnOpQr"]), block(["StUvWxYz0123456789", "q1w2e3r4t5y6u7i8o9"], y0=500)
    spans = [span(top, 0, 0, len(top.text), "private_key"), span(far, 1, 0, len(far.text), "private_key")]
    got = ids([top, far], spans)
    assert len(set(got)) == 2 and got[0] != got[-1]


def test_detector_output_gets_one_group_per_value():
    f = Fakes(3)
    jwt = f.jwt()
    lines = [f"export GITHUB_TOKEN={f.github_pat()}", f"DB_PASSWORD={f.password()}",
             f"Authorization: Bearer {jwt[:40]}", jwt[40:80], jwt[80:]]
    blocks = merge_lines([TextLine(text=t, box=(20, 20 + i * 22, max(10, len(t) * 9), 18)) for i, t in enumerate(lines)])
    spans = detect(blocks, mode="full")
    got = ids(blocks, spans)
    assert len(set(got)) == len(spans) and len(got) > len(spans)   # 줄바꿈된 JWT는 박스 여럿, 묶음 하나
