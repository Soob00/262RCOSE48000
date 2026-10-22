"""OCR이 '_'를 공백으로 읽거나 값이 줄바꿈될 때 시크릿 스팬을 꼬리까지 넓힌다. 값은 Fakes 난수."""
from pixelclean.data.synth.fakes import Fakes
from pixelclean.detect.pipeline import detect, extend_wrapped
from pixelclean.schema import Span

f = Fakes(seed=9)


def _span(text: str, value: str, typ: str = "token") -> Span:
    s = text.index(value)
    return Span(block=0, start=s, end=s + len(value), type=typ, confidence=0.95, source="rule", rule_id="jwt")


def test_tail_pieces_on_same_line_are_absorbed():
    jwt = f.jwt()
    head, sig = jwt.rsplit(".", 1)
    ocr = f"token={head}.{sig[:8]} {sig[8:14]}9 {sig[14:]}X"   # OCR이 '_' 자리를 공백으로
    matched = f"{head}.{sig[:8]}"
    sp = _span(ocr, matched)                                    # 정규식은 첫 공백 앞에서 멈췄다고 가정
    out = extend_wrapped(ocr, [sp])
    assert ocr[out[0].start:out[0].end] == ocr[ocr.index(head):]


def test_cli_options_after_a_short_password_are_not_absorbed():
    text = "mysql -u root -pSummer2024! --verbose --host db"
    sp = Span(block=0, start=16, end=27, type="password", confidence=0.7, source="rule", rule_id="struct-flag")
    assert extend_wrapped(text, [sp])[0].end == 27


def test_wrapped_connection_string_continues_on_next_line():
    conn = f.connection_string()
    cut = len(conn) - 6
    text = f"$ psql \"{conn[:cut]}\n{conn[cut:]}\" -c '\\dt'"
    sp = _span(text, conn[:cut], "connection_string")
    out = extend_wrapped(text, [sp])
    assert text[out[0].start:out[0].end] == f"{conn[:cut]}\n{conn[cut:]}"


def test_extension_never_crosses_into_next_span():
    a, b = f.github_pat(), f.slack_token()
    text = f"{a} {b}"
    s1 = Span(block=0, start=0, end=len(a), type="token", confidence=0.95, source="rule", rule_id="github-pat")
    s2 = Span(block=0, start=len(a) + 1, end=len(text), type="token", confidence=0.95, source="rule", rule_id="slack")
    out = extend_wrapped(text, [s1, s2])
    assert out[0].end <= out[1].start


def test_detect_full_masks_whole_wrapped_jwt_with_ocr_spaces():
    jwt = f.jwt()
    head, sig = jwt.rsplit(".", 1)
    text = f"[WARN] retry with token={head}.{sig[:10]} {sig[10:]}Q"
    # 꼬리가 토큰 스팬에 흡수되든, 엔트로피가 따로 잡든 — 마스킹 대상 스팬들의 합집합이 값 전체를 덮어야 한다
    covered = set()
    for s in detect([text], mode="full"):
        if s.type in ("token", "api_key"):
            covered.update(range(s.start, s.end))
    start = text.index(head)
    assert all(i in covered for i in range(start, len(text)) if text[i] != " ")
