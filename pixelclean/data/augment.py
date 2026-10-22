"""OCR 노이즈 증강: OCR을 거치지 않은 공개 텍스트에 문자 혼동·한글 자모 치환·종성 삭제를 입힌다.

모든 연산이 1문자 → 1문자 치환이라 문자 단위 BIO 라벨이 그대로 유지된다(삭제·삽입은 쓰지 않는다).
nlpaug OcrAug와 같은 계열의 혼동표를 직접 들고 있어 추가 의존성이 없다.
"""
from __future__ import annotations

import random

CONFUSIONS = {
    "0": "OoD", "O": "0Q", "o": "0", "1": "lI|", "l": "1I|", "I": "l1|", "5": "S", "S": "5", "8": "B", "B": "8",
    "2": "Z", "Z": "2", "6": "b", "b": "6", "g": "q9", "q": "g9", "9": "gq", "u": "v", "v": "u", "c": "e", "e": "c",
    "-": "_~", "_": "-", ".": ",", ",": ".", ":": ";", ";": ":", "'": "`", "`": "'",
}
# 모양이 비슷해 OCR이 자주 바꾸는 중성·종성 (인덱스는 유니코드 한글 조합 순서)
_JUNG_SWAP = {0: 4, 4: 0, 1: 5, 5: 1, 8: 13, 13: 8, 20: 0, 18: 20}   # ㅏ↔ㅓ, ㅐ↔ㅔ, ㅗ↔ㅜ, ㅣ→ㅏ, ㅡ→ㅣ
_JONG_SWAP = {4: 8, 8: 4, 16: 21, 21: 16, 1: 24, 17: 16}             # ㄴ↔ㄹ, ㅁ↔ㅇ, ㄱ→ㅋ, ㅂ→ㅁ
_BASE, _END = 0xAC00, 0xD7A3


def _hangul_noise(ch: str, r: random.Random) -> str:
    code = ord(ch) - _BASE
    cho, jung, jong = code // 588, (code % 588) // 28, code % 28
    roll = r.random()
    if jong and roll < 0.4:
        jong = 0                                   # 종성 삭제
    elif jong in _JONG_SWAP and roll < 0.7:
        jong = _JONG_SWAP[jong]
    elif jung in _JUNG_SWAP:
        jung = _JUNG_SWAP[jung]
    return chr(_BASE + cho * 588 + jung * 28 + jong)


def ocr_noise(text: str, rate: float = 0.03, seed: int | None = None) -> str:
    """길이를 보존하는 문자 치환. rate는 문자당 변형 확률."""
    r = random.Random(seed)
    out = []
    for ch in text:
        if r.random() < rate:
            if _BASE <= ord(ch) <= _END:
                ch = _hangul_noise(ch, r)
            elif ch in CONFUSIONS:
                ch = r.choice(CONFUSIONS[ch])
        out.append(ch)
    return "".join(out)
