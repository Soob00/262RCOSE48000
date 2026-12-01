"""C5a — 영문 열 이름 한 줄(`id username password role`)을 표 머리글로 알아본다. 룰북의 "표 열" 자리. 근거가 약한 후보였고, 개발용 벤치마크에서 미탐을 줄여 남겼다.

docs/PLAN_v3.12.md의 문제 후보 C5a. 사례의 값은 전부 지어낸 것이다. 좌표가 있는 사례는 OCR 조각(병합 전) 배치다.
"""
import pytest

from pixelclean.blocks.merge import merge_lines
from pixelclean.detect.pipeline import detect
from pixelclean.schema import AUX_TYPES, Block, TextLine

PW28 = "Hq7ZtLm2XwRk9PdNc4VbYs6JfGa8"
PW24 = "tR8mQw2xk4ZpLhN7cV5bYs3J"
HEX40 = "c82334673df5120ac90548c3760f5ee4b242281f"
HEX48 = "9b04e7c1a35f82d60e4b7a19c3f5028d6e1b47a0c92f35d8"
HEX32 = "4c1e09b7a52d8f306e7b1a94c05d2f83"
KO1, KO2 = "점검 내용을 정리하는 중입니다.", "값 반영 뒤 다음 단계로 넘어갑니다."
JWT = ["eyJhbGciOiAiSFMyNTYiLCAidHlwljoglkpXVCJ9.eyJzd", "WliOiAiMzM5NDcyNDkoNSIsICJuYW1lJjoglmJyYW5k",
       "b25wcmFOdCIsICJpYXQiOiAxNzAwMDAwMDAwfQE", "hGFDBA6IMwIC905CO_mgvK_OF4MVKoAcTYGmQ41", "ehM"]   # OCR이 둘째 점을 `E`로 읽은 JWT
# 개인 키 본문 줄(지어낸 base64)
B = ["RHqsmLVnAaMerwhJDJZypZXIbZsLhnjQIj5pQkFuG7Z1XTN1dJAIz9Shb7qZ",
     "IkZXGeRufuC3iDje+3536/u9zK+n21xp2A4ql/oL9tTsZ7sZEnpnQiKYba+H",
     "YpI6ZCXdF+Z381g/1dyEfzqn/C2XoxuMkWVZFYmCu2OF/wrrjAlz+LeTsBwi",
     "9VamUiIlYciZc8GWRQEG577WL6TpBgHkkTcKmwz9rDNFecC2XBndAwDOQnDt",
     "oNIQnCm/8zVu4MoJgIdwFoxl6Odqrpr39tp2fCIT5ejHUEuA1gNObCmQhAwb",
     "8M25Yx9h3Bjp+nIH7to7dkdqbGJRDbg1YWC7ZgvMBelFgMffhfm1jKvZgavB"]


def masked(text: str) -> list[tuple[str, str]]:
    """가린 글자와 타입 (글자만 넣는 사례)."""
    return [(text[sp.start:sp.end], sp.type) for sp in detect([text], mode="full", scope="mvp") if sp.type not in AUX_TYPES]


def masked_text(text: str, **kw) -> list[str]:
    return [text[sp.start:sp.end] for sp in detect([text], mode="full", **kw) if sp.type not in AUX_TYPES]


def L(text: str, x: float, y: float, w: float, h: float) -> TextLine:
    return TextLine(text=text, box=(x, y, w, h), confidence=0.95)


def screen(*rows: tuple[str, float, float]) -> list[Block]:
    """(글자, x, y) 줄들 — 줄마다 블록 하나. 글자 폭 9, 줄 높이 16."""
    return [Block(lines=[TextLine(text=t, box=(x, y, 9.0 * len(t), 16.0))]) for t, x, y in rows]


def masked_on(blocks: list[Block], **kw) -> list[str]:
    return sorted(blocks[sp.block].text[sp.start:sp.end] for sp in detect(blocks, mode="full", **kw) if sp.type not in AUX_TYPES)


def leaked(raw: list[TextLine], pieces: list[str]) -> list[str]:
    """조각(줄 전체 또는 줄의 일부) 가운데 80% 미만으로 가려진 것. 짧은 조각은 줄 전체일 때만 그 줄로 본다."""
    blocks = merge_lines(raw)
    spans = [s for s in detect(blocks, mode="full", scope="mvp") if s.type not in AUX_TYPES]
    out = []
    for p in pieces:
        best, found = 0.0, False
        for bi, b in enumerate(blocks):
            for ln, off in zip(b.lines, b.line_offsets()):
                if p == ln.text.strip() or (len(p) > 4 and p in ln.text):
                    found = True
                    a = off + ln.text.find(p)
                    best = max(best, sum(any(s.block == bi and s.start <= i < s.end for s in spans) for i in range(a, a + len(p))) / len(p))
        assert found, p
        if best < 0.8:
            out.append(p)
    return out


def test_password_column_under_single_spaced_english_header():
    # OCR은 열 사이 넓은 간격을 공백 하나로, 한 행의 칸들을 한 줄로 읽는다
    # 값이 열 x에 오도록 줄을 칸 단위로 쪼갠다
    blocks = screen(("id username password role", 0, 0), ("1 minsu.kim", 0, 24), ("letmein", 108, 24), ("admin", 198, 24),
                    ("2 jieun", 0, 48), ("39208528", 108, 48), ("viewer", 198, 48))
    assert masked_on(blocks) == ["39208528", "letmein"]


def test_header_stop_words_keep_prose_from_becoming_a_table_header():
    blocks = screen(("Reset your password now", 0, 0), ("Enter", 0, 24), ("the code 482913", 99, 24))
    assert masked_on(blocks) == []
