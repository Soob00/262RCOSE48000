from pixelclean.blocks.backmap import span_to_boxes
from pixelclean.blocks.merge import join_fragments, merge_lines
from pixelclean.schema import Block, Span, TextLine

CW = 10.0  # 고정폭 글자 너비


def line(text: str, x: float, y: float, h: float = 20, chars: bool = True) -> TextLine:
    cb = [(x + i * CW, x + (i + 1) * CW) for i in range(len(text))] if chars else None
    return TextLine(text=text, box=(x, y, len(text) * CW, h), char_boxes=cb)


def test_same_x_and_close_y_merge_into_one_block():
    blocks = merge_lines([line("aaa", 50, 100), line("bbb", 52, 125), line("ccc", 50, 150)])
    assert [b.text for b in blocks] == ["aaa\nbbb\nccc"]


def test_far_y_or_shifted_x_starts_new_block():
    blocks = merge_lines([line("aaa", 50, 100), line("bbb", 50, 200), line("ccc", 90, 225)])
    assert [b.text for b in blocks] == ["aaa", "bbb", "ccc"]


def test_two_columns_stay_separate():
    blocks = merge_lines([line("left1", 10, 100), line("right1", 400, 100),
                          line("left2", 10, 125), line("right2", 400, 125)])
    assert sorted(b.text for b in blocks) == ["left1\nleft2", "right1\nright2"]


def test_fragments_on_same_row_join_with_space_only_when_gapped():
    gapped = join_fragments([line("export", 10, 100), line("KEY=abc", 90, 100)])
    assert [l.text for l in gapped] == ["export KEY=abc"]
    assert len(gapped[0].char_boxes) == len(gapped[0].text)

    touching = join_fragments([line("ghp_", 10, 100), line("_eNxDf15", 40, 100)])  # 박스가 겹치고 "_"가 중복
    assert [l.text for l in touching] == ["ghp_eNxDf15"]
    assert len(touching[0].char_boxes) == len(touching[0].text)


def test_span_maps_to_padded_box():
    block = Block(lines=[line("key=SECRETVALUE end", 100, 50)])
    s = block.text.index("SECRETVALUE")
    [box] = span_to_boxes(block, Span(start=s, end=s + 11, type="api_key", confidence=0.9))
    x, y, w, h = box.box
    assert x == 100 + s * CW - CW and w == 11 * CW + 2 * CW  # 좌우 1문자 패딩
    assert y < 50 and y + h > 70 and box.masked_by_default


def test_span_across_lines_yields_one_box_per_line():
    block = Block(lines=[line("token: eyJhbGci", 100, 50), line("OiJIUzI1NiJ9.x", 100, 75), line("next", 100, 100)])
    s = block.text.index("eyJ")
    e = block.text.index(".x") + 2
    boxes = span_to_boxes(block, Span(start=s, end=e, type="token", confidence=0.9))
    assert len(boxes) == 2
    assert boxes[0].box[1] < boxes[1].box[1]
    assert boxes[1].box[0] == 100 - CW  # 둘째 라인은 라인 처음부터(패딩 포함)


def test_proportional_fallback_without_char_boxes():
    block = Block(lines=[line("0123456789", 0, 0, chars=False)])
    [box] = span_to_boxes(block, Span(start=5, end=10, type="phone", confidence=0.9), image_size=(100, 40))
    x, _, w, _ = box.box
    assert x == 40 and x + w == 100  # 패딩 후 이미지 경계로 클립


def test_aux_types_not_masked_by_default():
    block = Block(lines=[line("commit 3f2b8c1e9a4d", 0, 0)])
    [box] = span_to_boxes(block, Span(start=7, end=19, type="hash_or_id", confidence=0.6))
    assert box.masked_by_default is False
