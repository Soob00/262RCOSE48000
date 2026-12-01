"""OCR 엔진 추상화. 엔진은 RGB ndarray를 받아 TextLine 리스트를 돌려주기만 하면 된다."""
from __future__ import annotations

import os
from typing import Protocol

import numpy as np

from pixelclean.ocr.preprocess import preprocess
from pixelclean.schema import TextLine


class OcrEngine(Protocol):
    name: str

    def recognize(self, image: np.ndarray) -> list[TextLine]:
        """image는 RGB uint8 (H, W, 3). 좌표는 입력 이미지 픽셀 기준."""
        ...


def run_ocr(engine: OcrEngine, image: np.ndarray) -> list[TextLine]:
    """전처리 → OCR → 좌표를 원본 픽셀로 되돌림."""
    prepared, scale = preprocess(image)
    lines = engine.recognize(prepared)
    if scale == 1.0:
        return lines
    return [TextLine(
        text=l.text, confidence=l.confidence,
        box=tuple(v / scale for v in l.box),
        char_boxes=[(a / scale, b / scale) for a, b in l.char_boxes] if l.char_boxes else None,
    ) for l in lines]


def load_engine(name: str | None = None) -> OcrEngine:
    """auto: PaddleOCR 시도 후 실패하면 RapidOCR (계획서 체크포인트 1의 폴백 규칙). 이름을 안 주면 PIXELCLEAN_OCR(기본 auto)."""
    name = name or os.environ.get("PIXELCLEAN_OCR", "auto")
    if name in ("auto", "paddle"):
        try:
            from pixelclean.ocr.paddle import PaddleEngine
            return PaddleEngine()
        except Exception:
            if name == "paddle":
                raise
    if name not in ("auto", "rapid"):
        raise ValueError(f"모르는 OCR 엔진: {name} (auto | paddle | rapid)")
    from pixelclean.ocr.rapid import RapidEngine
    return RapidEngine()
