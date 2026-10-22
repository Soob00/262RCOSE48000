"""Stage 1 디코딩은 가중치 없이 테스트한다(확률 행렬을 직접 만들어 넣는다). torch가 필요 없다."""
import numpy as np

from pixelclean.detect.model.chars import MAX_CHARS, to_words, windows
from pixelclean.detect.model.infer import LABELS, decode
from pixelclean.schema import NL_TOKEN


def probs_for(text: str, spans: list[tuple[int, int, str, float]]) -> np.ndarray:
    p = np.zeros((len(text), len(LABELS)))
    for i, c in enumerate(text):
        if c != " ":
            p[i, 0] = 1.0
    for start, end, typ, conf in spans:
        for i in range(start, end):
            if text[i] == " ":
                continue
            tag = ("B-" if i == start else "I-") + typ
            p[i] = 0
            p[i, 0], p[i, LABELS.index(tag)] = 1 - conf, conf
    return p


def test_low_confidence_entity_is_kept_under_recall_first_threshold():
    text = "비번 summer2024! 이야"
    p = probs_for(text, [(3, 14, "password", 0.4)])  # argmax는 O(0.6)지만 1-P(O)=0.4 ≥ 0.35
    [sp] = decode(text, p, threshold=0.35)
    assert (sp.start, sp.end, sp.type, sp.source) == (3, 14, "password", "model")
    assert decode(text, p, threshold=0.5) == []


def test_space_inside_span_is_bridged_and_adjacent_entities_split():
    text = "서울시 강남구 010-5555-0199"
    p = probs_for(text, [(0, 7, "address", 0.9), (8, 21, "phone", 0.9)])
    assert [(s.start, s.end, s.type) for s in decode(text, p, 0.35)] == [(0, 7, "address"), (8, 21, "phone")]


def test_newline_becomes_nl_token_and_long_blocks_are_windowed():
    assert to_words("a\nb") == ["a", NL_TOKEN, "b"]
    spans = windows(MAX_CHARS * 2 + 10)
    assert spans[0][0] == 0 and spans[-1][1] == MAX_CHARS * 2 + 10
    assert all(b - a <= MAX_CHARS for a, b in spans)
    assert all(nxt[0] < cur[1] for cur, nxt in zip(spans, spans[1:]))  # 윈도우가 겹쳐 경계의 스팬을 놓치지 않는다
