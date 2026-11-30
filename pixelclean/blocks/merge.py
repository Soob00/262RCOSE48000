"""OCR 라인 → 블록 병합. 같은 x 시작(±1문자폭)이고 y 간격이 라인높이×1.3 이하면 같은 블록."""
from __future__ import annotations

from pixelclean.schema import Block, TextLine

Y_GAP_FACTOR = 1.3
X_TOLERANCE_CHARS = 1.0


def char_width(line: TextLine) -> float:
    return line.box[2] / max(1, len(line.text))


def _continues(prev: TextLine, line: TextLine, block_x: float) -> bool:
    px, py, pw, ph = prev.box
    x, y, w, h = line.box
    tol = X_TOLERANCE_CHARS * max(char_width(prev), char_width(line))
    height = max(ph, h)
    same_scale = min(ph, h) / height > 0.6  # 제목과 본문처럼 글자 크기가 다르면 끊는다
    # 기준은 top 간 거리 ≤ 라인높이×1.3. OCR 박스가 글자에 딱 붙어 line-height 1.6 이상인 화면에서
    # 이 기준만으로는 끊기므로, 라인 사이 빈 공간이 라인높이×0.6 이하인 경우도 이어 붙인다.
    top_to_top = y - py
    gap = y - (py + ph)
    close = 0 < top_to_top <= height * Y_GAP_FACTOR or 0 <= gap <= height * 0.6
    return same_scale and close and abs(x - block_x) <= tol


def _same_row(a: TextLine, b: TextLine) -> bool:
    overlap = min(a.box[1] + a.box[3], b.box[1] + b.box[3]) - max(a.box[1], b.box[1])
    return overlap > 0.6 * min(a.box[3], b.box[3])


def _join(a: TextLine, b: TextLine) -> TextLine:
    ax1, bx0 = a.box[0] + a.box[2], b.box[0]
    cw = max(char_width(a), char_width(b))
    # 검출 박스는 글자 둘레에 패딩이 붙어 공백 한 칸을 거의 다 먹는다 → 공백 판단은 글리프(문자 박스) 간격으로 한다
    if a.char_boxes and b.char_boxes:
        gap = b.char_boxes[0][0] - a.char_boxes[-1][1]
    else:
        gap = bx0 - ax1 + 0.5 * cw
    y0 = min(a.box[1], b.box[1])
    y1 = max(a.box[1] + a.box[3], b.box[1] + b.box[3])
    b_text, b_chars = b.text, b.char_boxes
    if gap < -0.5 * cw:
        # 검출 박스가 겹치면 경계 문자를 양쪽이 다 읽는다 ("ghp_" + "_eNx…", "postgr" + "gresql") — 겹친 폭만큼의 중복을 버린다
        for k in range(min(4, max(1, round(-gap / cw) + 1), len(a.text), len(b_text)), 0, -1):
            if a.text[-k:] == b_text[:k]:
                b_text, b_chars = b_text[k:], b_chars[k:] if b_chars else None
                break
    # 토큰 중간에서 끊긴 조각은 간격이 거의 없다. 여기에 공백을 넣으면 시크릿 정규식이 깨진다
    sep = " " if gap >= 0.35 * cw else ""
    chars = None
    if a.char_boxes and b_chars is not None:
        chars = a.char_boxes + ([(ax1, max(ax1, bx0))] if sep else []) + b_chars
    return TextLine(text=f"{a.text}{sep}{b_text}", box=(a.box[0], y0, b.box[0] + b.box[2] - a.box[0], y1 - y0),
                    char_boxes=chars, confidence=min(a.confidence, b.confidence))


def join_fragments(lines: list[TextLine], max_gap_chars: float = 3.0) -> list[TextLine]:
    """텍스트 검출기는 넓은 공백에서 한 라인을 여러 조각으로 끊는다. 같은 행의 가까운 조각을 공백으로 잇는다."""
    out: list[TextLine] = []
    for line in sorted(lines, key=lambda l: l.box[0]):
        for i, prev in enumerate(out):
            gap = line.box[0] - (prev.box[0] + prev.box[2])
            cw = max(char_width(prev), char_width(line))
            # 검출 박스가 1글자 넘게 겹치는 조각도 같은 줄이다(실화면 dev ide_009: 겹침 23px, 글자 폭 21px라 끊겨서
            # `connect("'postgr` + `gresql://…`의 스킴이 두 블록으로 갈렸다)
            if _same_row(prev, line) and -2.5 * cw <= gap <= max_gap_chars * cw:
                out[i] = _join(prev, line)
                break
        else:
            out.append(line)
    return out


def merge_lines(lines: list[TextLine]) -> list[Block]:
    lines = join_fragments(lines)
    ordered = sorted(lines, key=lambda l: (l.box[1], l.box[0]))
    open_blocks: list[list[TextLine]] = []
    for line in ordered:
        for group in open_blocks:
            if _continues(group[-1], line, group[0].box[0]):
                group.append(line)
                break
        else:
            open_blocks.append([line])
    open_blocks.sort(key=lambda g: (g[0].box[1], g[0].box[0]))
    return [Block(lines=g) for g in open_blocks]
