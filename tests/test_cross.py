"""Stage 2 cross-encoder 입력 구성 — 모델 없이 검사한다."""
from pixelclean.detect.filter.cross import AFTER_CHARS, BEFORE_CHARS, CAND_CLOSE, CAND_OPEN, build_input


def test_candidate_is_wrapped_and_newlines_kept_visible():
    text = "DB_HOST=db\nDB_PASS=summer2024!\nDB_PORT=5432"
    s = text.index("summer")
    out = build_input(text, s, s + len("summer2024!"))
    assert f"{CAND_OPEN}summer2024!{CAND_CLOSE}" in out
    assert "\n" not in out and "⏎" in out          # 줄 경계가 토큰으로 남는다
    assert out.index("DB_PASS=") < out.index(CAND_OPEN) < out.index("DB_PORT")


def test_context_window_is_bounded():
    text = "x" * 1000 + "SECRET" + "y" * 1000
    out = build_input(text, 1000, 1006)
    before, rest = out.split(CAND_OPEN)
    after = rest.split(CAND_CLOSE)[1]
    assert len(before) == BEFORE_CHARS and len(after) == AFTER_CHARS


def test_window_clamps_at_text_edges():
    out = build_input("k=v", 2, 3)
    assert out == f"k={CAND_OPEN}v{CAND_CLOSE}"
