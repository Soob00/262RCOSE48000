"""전처리: 다크테마 자동 반전, 글자 높이에 맞춘 확대.

확대 규칙은 PIXELCLEAN_OCR_TARGET_HEIGHT(px)로 고른다:
  0 (기본)  글자 높이가 20px 미만일 때만 2배
  N > 0     어림한 글자 높이가 N이 되도록 확대(1배 미만으로 줄이지는 않는다, 최대 4배) — 실험용

실험(2026-11-30, 룰북 기준 잡음 벤치마크 216장·값 816개): 작은 글씨를 더 키우면 나아지는지 봤다. 나아지지 않았다.
  값 무오류 비율  9px: 31% → 28%(N=28) · 27%(N=36)   11px: 57% → 54% · 54%   전체: 62% → 61% · 63%
  OCR 지연 p50   1.21초 → 1.42초 · 1.55초
더 키워도 득이 없고 지연만 늘어 기본은 0으로 둔다(보간으로는 뭉개진 획이 되살아나지 않기 때문으로 보인다 — 추정).
작은 캡처는 확대 배율이 아니라 다른 수단(인식 모델 등)을 봐야 한다.
"""
from __future__ import annotations

import os

import numpy as np

MIN_TEXT_HEIGHT = 20
DARK_LUMA = 110
MAX_UPSCALED_SIDE = 4000
MAX_SCALE = 4.0
DEFAULT_TARGET_HEIGHT = 0.0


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


def target_height() -> float:
    return float(os.environ.get("PIXELCLEAN_OCR_TARGET_HEIGHT", DEFAULT_TARGET_HEIGHT))


def choose_scale(text_height: float, longest_side: int, target: float | None = None) -> float:
    """확대 배율. 확대한 긴 변이 MAX_UPSCALED_SIDE를 넘지 않게 낮춘다(OCR 지연이 면적에 비례한다)."""
    target = target_height() if target is None else target
    if target <= 0:
        return 2.0 if text_height < MIN_TEXT_HEIGHT and longest_side * 2 <= MAX_UPSCALED_SIDE else 1.0
    scale = min(MAX_SCALE, target / max(1.0, text_height), MAX_UPSCALED_SIDE / max(1, longest_side))
    return round(scale * 4) / 4 if scale >= 1.25 else 1.0   # 0.25 단계. 1.25배 미만은 득이 없어 그대로 둔다


def preprocess(image: np.ndarray) -> tuple[np.ndarray, float]:
    """(전처리된 이미지, 확대 배율). 호출자는 OCR 좌표를 배율로 나눠 원본 픽셀로 되돌린다."""
    out = image[..., :3]
    if is_dark(out):
        out = 255 - out
    h, w = out.shape[:2]
    scale = choose_scale(estimate_text_height(out), max(h, w))
    if scale != 1.0:
        import cv2
        out = cv2.resize(out, (round(w * scale), round(h * scale)), interpolation=cv2.INTER_CUBIC)
    return np.ascontiguousarray(out), scale
