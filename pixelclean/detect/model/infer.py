"""Stage 1 추론: 문자별 P(entity) = 1 - P(O)가 임계값을 넘으면 후보 — argmax보다 recall 쪽으로 기운다."""
from __future__ import annotations

import numpy as np

from pixelclean.config.presets import threshold
from pixelclean.detect.model.chars import to_words, windows
from pixelclean.detect.pipeline import Stage1Fn
from pixelclean.schema import Span, bio_labels

LABELS = bio_labels()


def decode(text: str, probs: np.ndarray, threshold: float, block: int = 0) -> list[Span]:
    """probs: (문자 수, 라벨 수). 토큰이 없던 문자(공백)는 행이 전부 0이고, 스팬 안쪽 공백은 이어 붙인다."""
    types: list[str | None] = []
    conf = np.zeros(len(text))
    for i, p in enumerate(probs):
        if p.sum() == 0 or 1 - p[0] < threshold:
            types.append(None)
            continue
        k = 1 + int(np.argmax(p[1:]))
        types.append(LABELS[k][2:])
        conf[i] = 1 - p[0]
    spans, i = [], 0
    while i < len(text):
        if types[i] is None:
            i += 1
            continue
        j, typ = i + 1, types[i]
        while j < len(text):
            starts_new = LABELS[int(np.argmax(probs[j]))].startswith("B-")
            if types[j] == typ and not starts_new:
                j += 1
            elif text[j] == " " and j + 1 < len(text) and types[j + 1] == typ:
                j += 1  # 스팬 중간의 공백(토큰 없음)
            else:
                break
        spans.append(Span(block=block, start=i, end=j, type=typ, source="model",
                          confidence=float(np.clip(conf[i:j][conf[i:j] > 0].mean(), 0, 1))))
        i = j
    return spans


def load_stage1_probs(model_dir: str, device: str | None = None):
    """model_dir → fn(text) -> (문자 수, 라벨 수) 확률. 임계값 스윕(eval/curve.py)은 이걸 한 번만 돌리고 decode만 반복한다."""
    import torch
    from transformers import AutoModelForTokenClassification, AutoTokenizer

    tok = AutoTokenizer.from_pretrained(model_dir)
    model = AutoModelForTokenClassification.from_pretrained(model_dir).eval()
    device = device or ("cuda" if torch.cuda.is_available() else "cpu")
    model.to(device)

    @torch.inference_mode()
    def char_probs(text: str) -> np.ndarray:
        probs = np.zeros((len(text), len(LABELS)))
        hits = np.zeros(len(text))
        for a, b in windows(len(text)):
            enc = tok(to_words(text[a:b]), is_split_into_words=True, truncation=True, max_length=512,
                      return_tensors="pt").to(device)
            p = model(**enc).logits[0].softmax(-1).cpu().numpy()
            seen = set()
            for t, wid in enumerate(enc.word_ids()):
                if wid is not None and wid not in seen:
                    seen.add(wid)
                    probs[a + wid] += p[t]
                    hits[a + wid] += 1
        return probs / np.maximum(hits, 1)[:, None]  # 겹치는 윈도우는 평균

    return char_probs


def load_stage1(model_dir: str, device: str | None = None) -> Stage1Fn:
    char_probs = load_stage1_probs(model_dir, device)

    def stage1(texts: list[str], preset: str = "balanced") -> list[list[Span]]:
        thr = threshold(preset, "stage1_entity_threshold")
        return [decode(t, char_probs(t), thr, block=i) if t.strip() else [] for i, t in enumerate(texts)]

    return stage1
