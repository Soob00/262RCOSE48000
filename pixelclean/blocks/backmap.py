"""스팬(블록 문자 오프셋) → 라인별 픽셀 박스. 좌우 1문자폭 패딩, 과대 마스킹 허용."""
from __future__ import annotations

from pixelclean.blocks.merge import char_width
from pixelclean.schema import AUX_TYPES, Block, DetectedBox, Span, TextLine

PAD_CHARS = 1.0
PAD_Y_RATIO = 0.1


def _x_range(line: TextLine, a: int, b: int) -> tuple[float, float]:
    """라인 안 문자 [a, b)의 x 범위. 문자 좌표가 없거나 길이가 안 맞으면 비례 보간."""
    x, _, w, _ = line.box
    cb = line.char_boxes
    if cb and len(cb) == len(line.text):
        known = [c for c in cb[a:b] if c[1] > c[0]]
        if known:
            return min(c[0] for c in known), max(c[1] for c in known)
    n = max(1, len(line.text))
    return x + w * a / n, x + w * b / n


def span_to_boxes(block: Block, span: Span, image_size: tuple[int, int] | None = None) -> list[DetectedBox]:
    boxes = []
    for line, off in zip(block.lines, block.line_offsets()):
        a, b = max(span.start, off) - off, min(span.end, off + len(line.text)) - off
        if a >= b:
            continue
        x0, x1 = _x_range(line, a, b)
        pad = PAD_CHARS * char_width(line)
        _, y, _, h = line.box
        x0, x1, y0, y1 = x0 - pad, x1 + pad, y - h * PAD_Y_RATIO, y + h * (1 + PAD_Y_RATIO)
        if image_size:
            x0, y0 = max(0.0, x0), max(0.0, y0)
            x1, y1 = min(float(image_size[0]), x1), min(float(image_size[1]), y1)
        boxes.append(DetectedBox(
            type=span.type, confidence=round(span.confidence, 4), source=span.source,
            box=(round(x0, 1), round(y0, 1), round(x1 - x0, 1), round(y1 - y0, 1)),
            masked_by_default=span.type not in AUX_TYPES, reason=span.reason))
    return boxes


def spans_to_boxes(blocks: list[Block], spans: list[Span],
                   image_size: tuple[int, int] | None = None) -> list[DetectedBox]:
    return [box for sp in spans for box in span_to_boxes(blocks[sp.block], sp, image_size)]
