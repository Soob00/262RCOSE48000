"""확인 알림: OCR이 자신 없게 읽은 글자 줄을 "직접 확인할 곳"으로 알려 준다 (2026-12-01).

흐리거나 작은 글씨에서 OCR이 키 이름·값을 틀리게 읽으면 탐지 규칙은 근거를 잃는다. rules-v3.13의 레드팀 실사용 미탐 16건 중 15건이
그런 화면(폭 381~537px, 글자 줄 높이 12~16px)이었고, 사람 눈에는 대부분 읽힌다. 이런 줄은 가리지 않고 사용자에게 확인을 부탁한다.
탐지(무엇을 가릴지)와는 따로 돈다 — 가림 박스는 바꾸지 않는다.

기준: ASCII 영숫자가 6자 이상인 줄(시크릿이 들어 있을 수 있는 줄) 가운데
  OCR 신뢰도 < 0.80, 또는 줄 높이 ≤ 13px(원본 픽셀)이고 신뢰도 < 0.93.
같은 OCR 결과로 잰 값 — 기준값을 레드팀을 보고 골랐으므로 미탐 쪽은 사후 수치다:
  레드팀 실사용 미탐 16건 중 14건이 알림 영역 안. 알림이 뜬 화면(미탐 없는 화면 중) 레드팀 11%, 기존 평가셋 2%, 잡음 벤치마크 6%.
"""
from __future__ import annotations

import re
from typing import Sequence

from pixelclean.schema import TextLine

MIN_ASCII_ALNUM = 6
LOW_CONFIDENCE = 0.80
SMALL_TEXT_PX = 13
SMALL_TEXT_CONFIDENCE = 0.93
_ALNUM = re.compile(r"[A-Za-z0-9]")


def needs_review(line: TextLine) -> bool:
    if len(_ALNUM.findall(line.text)) < MIN_ASCII_ALNUM:
        return False   # 한글 문장·아이콘 줄 — 개발 시크릿이 들어 있지 않다
    c = line.confidence
    return c < LOW_CONFIDENCE or (line.box[3] <= SMALL_TEXT_PX and c < SMALL_TEXT_CONFIDENCE)


def review_regions(lines: Sequence[TextLine]) -> list[tuple[float, float, float, float]]:
    """확인이 필요한 줄의 박스(x, y, w, h, 원본 픽셀). OCR 결과의 줄을 그대로 쓴다 — 글자는 돌려주지 않는다."""
    return [tuple(round(v, 1) for v in ln.box) for ln in lines if needs_review(ln)]
