"""문자 단위 입력 공통 처리: 블록 텍스트 → 문자 "단어" 리스트, 슬라이딩 윈도우. 학습과 추론이 같이 쓴다."""
from __future__ import annotations

from pixelclean.schema import NL, NL_TOKEN

MAX_CHARS = 384   # 문자 1개가 서브워드 1~2개가 되므로 512 토큰 한도 안쪽으로 여유를 둔다
STRIDE = 256


def to_words(text: str) -> list[str]:
    """문자 하나가 한 단어. 라인 경계는 [NL] 특수 토큰, 공백은 토크나이저가 버리므로 자리만 지킨다."""
    return [NL_TOKEN if c == NL else c for c in text]


def windows(n_chars: int) -> list[tuple[int, int]]:
    if n_chars <= MAX_CHARS:
        return [(0, n_chars)]
    out, start = [], 0
    while start < n_chars:
        out.append((start, min(n_chars, start + MAX_CHARS)))
        if start + MAX_CHARS >= n_chars:
            break
        start += STRIDE
    return out
