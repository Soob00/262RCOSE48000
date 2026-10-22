"""Stage 2 cross-encoder: (후보, 주변 문맥) → P(genuine). LightGBM 피처 24개 대신 문맥을 통째로 읽는다.

입력 형식: `<문맥 앞> [CAND] <후보> [/CAND] <문맥 뒤>` — 후보 경계를 특수 토큰으로 표시해 모델이 "무엇을 판단하는지" 알게 한다.
학습은 train_cross.py, 추론은 load_cross()가 돌려주는 함수. 둘 다 같은 build_input()을 쓴다.
"""
from __future__ import annotations

from pixelclean.schema import NL

CAND_OPEN, CAND_CLOSE = "[CAND]", "[/CAND]"
BEFORE_CHARS, AFTER_CHARS = 200, 80  # 앞 문맥이 더 중요하다(키 이름·할당문). 합쳐서 256토큰 안에 들어오게


def build_input(text: str, start: int, end: int) -> str:
    before = text[max(0, start - BEFORE_CHARS):start]
    after = text[end:end + AFTER_CHARS]
    # 줄바꿈은 토크나이저가 공백으로 뭉개므로 문자로 남긴다 — Stage 1의 [NL]과 같은 이유
    return f"{before}{CAND_OPEN}{text[start:end]}{CAND_CLOSE}{after}".replace(NL, " ⏎ ")


def load_cross(model_dir: str, device: str | None = None, batch_size: int = 32):
    """model_dir → fn(items: list[(text, start, end)]) -> list[P(genuine)]"""
    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    tok = AutoTokenizer.from_pretrained(model_dir)
    model = AutoModelForSequenceClassification.from_pretrained(model_dir).eval()
    device = device or ("cuda" if torch.cuda.is_available() else "cpu")
    model.to(device)

    @torch.inference_mode()
    def score(items: list[tuple[str, int, int]]) -> list[float]:
        out: list[float] = []
        for i in range(0, len(items), batch_size):
            batch = [build_input(t, s, e) for t, s, e in items[i:i + batch_size]]
            enc = tok(batch, truncation=True, max_length=256, padding=True, return_tensors="pt").to(device)
            out += model(**enc).logits.softmax(-1)[:, 1].tolist()
        return out

    return score
