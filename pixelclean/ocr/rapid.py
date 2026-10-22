"""RapidOCR(ONNX Runtime) 어댑터. PP-OCRv5 한국어 인식 모델 + 문자 단위 박스."""
from __future__ import annotations

import os

import numpy as np

from pixelclean.schema import TextLine


def align_char_boxes(text: str, chars: list[tuple[str, float, float]]) -> list[tuple[float, float]] | None:
    """엔진은 공백을 뺀 문자만 박스를 준다. text와 같은 길이로 맞추고 공백은 양옆 문자 사이 구간으로 채운다."""
    if sum(not c.isspace() for c in text) != len(chars):
        return None
    boxes: list[tuple[float, float] | None] = []
    it = iter(chars)
    for c in text:
        boxes.append(None if c.isspace() else next(it)[1:])
    for i, b in enumerate(boxes):
        if b is None:
            left = next((boxes[j][1] for j in range(i - 1, -1, -1) if boxes[j]), None)
            right = next((boxes[j][0] for j in range(i + 1, len(boxes)) if boxes[j]), None)
            edge = left if left is not None else right
            boxes[i] = (left if left is not None else edge, right if right is not None else edge)
    return boxes  # type: ignore[return-value]


class RapidEngine:
    name = "rapidocr"

    def __init__(self, det_limit_side: int | None = None, rec_lang: str = "korean", rec_version: str = "PP-OCRv5",
                 rec_type: str = "mobile", det_version: str = "PP-OCRv5", det_type: str = "mobile",
                 det_lang: str = "ch"):
        from rapidocr import RapidOCR
        from rapidocr.utils.typings import LangDet, LangRec, ModelType, OCRVersion

        self.name = f"rapidocr[{rec_lang}-{rec_version}-{rec_type}]"
        params = {
            "Global.log_level": "error",
            "Global.use_cls": False,  # 스크린샷은 회전이 없다. 켜 두면 한글 라인을 180° 뒤집어 읽는 오분류가 난다
            "Det.lang_type": LangDet(det_lang),
            "Det.ocr_version": OCRVersion(det_version),
            "Det.model_type": ModelType(det_type),
            "Rec.lang_type": LangRec(rec_lang),
            "Rec.ocr_version": OCRVersion(rec_version),
            "Rec.model_type": ModelType(rec_type),
        }
        limit = det_limit_side or int(os.environ.get("PIXELCLEAN_DET_LIMIT", "0"))
        if limit:
            params.update({"Det.limit_type": "max", "Det.limit_side_len": limit})
        self._engine = RapidOCR(params=params)

    def recognize(self, image: np.ndarray) -> list[TextLine]:
        # RapidOCR은 ndarray를 BGR로 가정한다
        out = self._engine(image[..., ::-1], use_cls=False, return_word_box=True, return_single_char_box=True)
        if out is None or out.txts is None:
            return []
        lines = []
        words = out.word_results or [None] * len(out.txts)
        for text, score, quad, word in zip(out.txts, out.scores, out.boxes, words):
            if not text.strip():
                continue
            quad = np.asarray(quad, dtype=float)
            x0, y0 = quad.min(axis=0)
            x1, y1 = quad.max(axis=0)
            chars = None
            if word:
                chars = align_char_boxes(text, flatten_words(
                    [(w, float(np.min(np.asarray(q)[:, 0])), float(np.max(np.asarray(q)[:, 0]))) for w, _, q in word]))
            lines.append(TextLine(text=text, box=(x0, y0, x1 - x0, y1 - y0), char_boxes=chars,
                                  confidence=float(score)))
        return lines


def flatten_words(words: list[tuple[str, float, float]]) -> list[tuple[str, float, float]]:
    """(단어, x0, x1) → 문자별 (문자, x0, x1). 한 엔트리가 여러 글자면 박스를 등분한다."""
    out = []
    for word, x0, x1 in words:
        chars = [c for c in word if not c.isspace()]
        for k, c in enumerate(chars):
            out.append((c, x0 + (x1 - x0) * k / len(chars), x0 + (x1 - x0) * (k + 1) / len(chars)))
    return out
