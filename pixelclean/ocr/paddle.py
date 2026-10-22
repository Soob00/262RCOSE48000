"""PaddleOCR 3.x (PP-OCRv5 korean) 어댑터.

주의: 이 환경에는 paddlepaddle/paddleocr를 설치하지 않아 실행 검증을 못 했다. 결과 키(rec_texts, rec_polys,
text_word, text_word_boxes)는 PaddleOCR 3.x 문서 기준이며, 설치 후 tests/test_ocr_engines.py로 확인해야 한다.
"""
from __future__ import annotations

import numpy as np

from pixelclean.ocr.rapid import align_char_boxes, flatten_words
from pixelclean.schema import TextLine


class PaddleEngine:
    name = "paddleocr"

    def __init__(self):
        from paddleocr import PaddleOCR  # 미설치면 ImportError → load_engine("auto")가 RapidOCR로 폴백

        self._engine = PaddleOCR(
            lang="korean", ocr_version="PP-OCRv5",
            use_doc_orientation_classify=False, use_doc_unwarping=False, use_textline_orientation=False)

    def recognize(self, image: np.ndarray) -> list[TextLine]:
        lines = []
        for res in self._engine.predict(image[..., ::-1], return_word_box=True):
            words = res.get("text_word") or [None] * len(res["rec_texts"])
            word_boxes = res.get("text_word_boxes") or [None] * len(res["rec_texts"])
            for text, score, poly, tw, twb in zip(res["rec_texts"], res["rec_scores"], res["rec_polys"],
                                                  words, word_boxes):
                if not text.strip():
                    continue
                poly = np.asarray(poly, dtype=float)
                x0, y0 = poly.min(axis=0)
                x1, y1 = poly.max(axis=0)
                chars = None
                if tw is not None and twb is not None:
                    chars = align_char_boxes(text, flatten_words(
                        [(w, float(np.min(np.asarray(b).reshape(-1, 2)[:, 0])),
                          float(np.max(np.asarray(b).reshape(-1, 2)[:, 0]))) for w, b in zip(tw, twb)]))
                lines.append(TextLine(text=text, box=(x0, y0, x1 - x0, y1 - y0), char_boxes=chars,
                                      confidence=float(score)))
        return lines
