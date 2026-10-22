"""실제 OCR 엔진 통합 테스트. 모델 로딩이 느려 기본은 건너뛴다: PIXELCLEAN_OCR_TESTS=1 로 켠다.

엔진을 바꾸거나 PaddleOCR를 새로 설치했을 때 어댑터(키 이름, 문자 박스)가 맞는지 확인하는 용도.
"""
import os

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from pixelclean.blocks.backmap import spans_to_boxes
from pixelclean.blocks.merge import merge_lines
from pixelclean.detect.pipeline import detect
from pixelclean.ocr.engine import run_ocr

pytestmark = pytest.mark.skipif(os.environ.get("PIXELCLEAN_OCR_TESTS") != "1", reason="PIXELCLEAN_OCR_TESTS=1 필요")

FONT = "C:/Windows/Fonts/malgun.ttf" if os.name == "nt" else "/usr/share/fonts/truetype/nanum/NanumGothic.ttf"
LINES = ["$ export DB_HOST=10.0.3.17", "담당자 연락처 010-5555-0199", "주민번호 900101-1234567"]  # 전부 가짜 값


def screenshot(dark: bool, size: int) -> np.ndarray:
    bg, fg = ((30, 30, 30), (220, 220, 220)) if dark else ((255, 255, 255), (20, 20, 20))
    img = Image.new("RGB", (900, 60 + len(LINES) * size * 2), bg)
    draw = ImageDraw.Draw(img)
    font = ImageFont.truetype(FONT, size)
    for i, text in enumerate(LINES):
        draw.text((24, 24 + i * size * 2), text, font=font, fill=fg)
    return np.asarray(img)


def engines():
    from pixelclean.ocr.rapid import RapidEngine
    yield RapidEngine
    try:
        import paddleocr  # noqa: F401
        from pixelclean.ocr.paddle import PaddleEngine
        yield PaddleEngine
    except ImportError:
        pass


@pytest.mark.parametrize("engine_cls", list(engines()), ids=lambda c: c.__name__)
@pytest.mark.parametrize("dark,size", [(False, 24), (True, 24), (True, 13)])  # 13px은 2배 확대 경로
def test_engine_finds_korean_pii_with_char_boxes(engine_cls, dark, size):
    image = screenshot(dark, size)
    lines = run_ocr(engine_cls(), image)
    assert any(l.char_boxes and len(l.char_boxes) == len(l.text) for l in lines)
    blocks = merge_lines(lines)
    boxes = spans_to_boxes(blocks, detect(blocks, mode="rules"), (image.shape[1], image.shape[0]))
    assert {"phone", "rrn"} <= {b.type for b in boxes}
    phone = next(b for b in boxes if b.type == "phone")
    row_y = 24 + 1 * size * 2
    assert abs(phone.box[1] - row_y) < size  # 확대 후에도 좌표가 원본 픽셀로 돌아와야 한다
    assert phone.box[0] > 24 + size * 3      # 라인 전체가 아니라 번호 부분만 가린다
