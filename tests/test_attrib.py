"""미탐 단계 분해(eval/attrib.py): 단계별 재현과, 다시 밟은 경로가 제품 경로와 같은 결과를 내는지. 값은 전부 지어낸 것."""
from pixelclean.detect.pipeline import detect
from pixelclean.eval.attrib import attribute, gold_range, trace
from pixelclean.schema import Block, TextLine

HEX40 = "9b04e7c1a35f82d60e4b7a19c3f5028d6e1b47a0"
CW, H = 9.0, 16.0


def screen(*rows: tuple[str, float, float]) -> list[Block]:
    return [Block(lines=[TextLine(text=t, box=(x, y, CW * len(t), H))]) for t, x, y in rows]


def box_of(blocks: list[Block], piece: str) -> dict:
    for b in blocks:
        for ln in b.lines:
            if piece in ln.text:
                a = ln.text.find(piece)
                return {"box": [ln.box[0] + CW * a, ln.box[1], CW * len(piece), H], "text": piece}
    raise AssertionError(piece)


def key(spans):
    return sorted((s.block, s.start, s.end, s.type, s.rule_id, s.reason) for s in spans)


def test_trace_final_matches_the_product_path():
    for blocks in [
        screen(("젠킨스 비번 뭐였지?", 40, 0), ("panda7137", 500, 40)),
        screen(("DATABASE_URL=postgres://app:Qw8!xT9z@prod-db:5432/app", 0, 0), ("password: mypassword99", 0, 24),
               ("회의록 https://docs.google.com/document/d/1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789abcdEFGH/edit", 0, 48)),
        screen(("id username password role", 0, 0), ("1 minsu.kim", 0, 24), ("Tiger_49x!", 108, 24), ("admin", 198, 24)),
        screen(("연락처 010-2345-6789, 메일 kim.dev@acme.co.kr", 0, 0), (f"commit {HEX40}", 0, 24)),
    ]:
        for scope in ("mvp", "all"):
            assert key(trace(blocks, scope=scope)["final"]) == key(detect(blocks, mode="full", scope=scope))


def test_gold_range_maps_a_box_back_to_characters():
    blocks = screen(("점검 내용", 0, 0), ("DB_PASSWORD=Tiger_49x! # 운영", 0, 24))
    bi, a, b = gold_range(blocks, tuple(box_of(blocks, "Tiger_49x!")["box"]))
    assert blocks[bi].text[a:b] == "Tiger_49x!"
    assert gold_range(blocks, (0, 400, 90, 16)) is None   # 그 자리에 OCR 줄이 없다


def stage_of(blocks, pieces, cover, read=(True, True, 0, 10)):
    return attribute(blocks, trace(blocks), [box_of(blocks, p) for p in pieces], cover, read)[0]


def test_stages():
    # 값은 제대로 읽혔는데 어느 규칙도 후보로 내지 않음
    blocks = screen(("잔액 조회 결과 ab12 입니다", 0, 0))
    assert stage_of(blocks, ["ab12"], [0.0]) == "no_candidate"
    # 엔트로피만 후보를 냈고 판별기가 해시로 내림
    blocks = screen((f"commit {HEX40}", 0, 0))
    assert stage_of(blocks, [HEX40], [0.0]) == "stage2_entropy"
    # 자리 규칙이 낸 후보를 판별기가 내림(코드 식)
    blocks = screen(("api_key = settings.vendor.lookup_key_name", 0, 0))
    assert stage_of(blocks, ["settings.vendor.lookup_key_name"], [0.0]) == "stage2"
    # OCR이 틀리게 읽음 / 줄이 없음 / 여러 줄 가운데 일부만 샘
    blocks = screen(("DB_PASSWORD=Tiger_49x!", 0, 0), ("x9", 0, 20))
    assert stage_of(blocks, ["Tiger_49x!"], [0.0], read=(True, False, 3, 10)) == "ocr_misread"
    assert attribute(blocks, trace(blocks), [{"box": [0, 400, 90, 16], "text": "x"}], [0.0], None)[0] == "ocr_line"
    assert stage_of(blocks, ["Tiger_49x!", "x9"], [1.0, 0.0]) == "wrap_tail"
