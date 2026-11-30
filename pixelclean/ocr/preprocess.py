"""전처리: 다크테마 자동 반전, 글자 높이가 20px 미만일 때만 2배 확대."""
from __future__ import annotations

import numpy as np

MIN_TEXT_HEIGHT = 20
DARK_LUMA = 110
MAX_UPSCALED_SIDE = 4000


def _luma(image: np.ndarray) -> np.ndarray:
    return image[..., :3] @ np.array([0.299, 0.587, 0.114])


def is_dark(image: np.ndarray) -> bool:
    return float(np.median(_luma(image))) < DARK_LUMA


def estimate_text_height(image: np.ndarray) -> float:
    """OCR을 돌리지 않고 글자 높이를 어림한다: 가로 투영에서 잉크가 있는 행 구간 길이의 중앙값."""
    luma = _luma(image)
    bg = np.median(luma)
    ink = np.abs(luma - bg) > 60
    rows = ink.mean(axis=1) > 0.004
    edges = np.flatnonzero(np.diff(np.concatenate(([0], rows.view(np.int8), [0]))))
    runs = edges[1::2] - edges[::2]
    runs = runs[(runs >= 5) & (runs <= 200)]
    return float(np.median(runs)) if len(runs) else float(MIN_TEXT_HEIGHT)


def preprocess(image: np.ndarray) -> tuple[np.ndarray, float]:
    """(전처리된 이미지, 확대 배율). 호출자는 OCR 좌표를 배율로 나눠 원본 픽셀로 되돌린다."""
    out = image[..., :3]
    if is_dark(out):
        out = 255 - out
    scale = 1.0
    h, w = out.shape[:2]
    if estimate_text_height(out) < MIN_TEXT_HEIGHT and max(h, w) * 2 <= MAX_UPSCALED_SIDE:
        import cv2
        scale = 2.0
        out = cv2.resize(out, (w * 2, h * 2), interpolation=cv2.INTER_CUBIC)
    return np.ascontiguousarray(out), scale
