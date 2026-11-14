import pytest

from pixelclean.data.augment import ocr_noise
from pixelclean.data.loaders import check_role, load
from pixelclean.data.synth.align import transfer_spans
from pixelclean.data.synth.fakes import Fakes
from pixelclean.data.synth.templates import HOLDOUT, TEMPLATES, assert_no_holdout, make_sample, template_ids
from pixelclean.data.to_char_bio import (bio_to_spans, from_fragments, from_spans, from_token_bio, map_label,
                                         spans_to_bio, to_char_bio)
from pixelclean.detect.filter.features import FEATURE_NAMES, extract
from pixelclean.detect.pipeline import detect, merge_spans
from pixelclean.eval.metrics import Counts, box_coverage, box_iou, cohen_kappa, pixel_scores
from pixelclean.schema import ALL_TYPES, DetectResponse, Span, bio_labels


def test_taxonomy_is_15_classes_31_labels():
    assert len(ALL_TYPES) == 15 and len(bio_labels()) == 31


def test_schema_contract_roundtrip():
    payload = {"boxes": [{"type": "api_key", "confidence": 0.97, "box": [1, 2, 3, 4], "source": "both",
                          "masked_by_default": True}],
               "latency_ms": {"ocr": 1, "detect": 2, "total": 3}, "image_size": [100, 50]}
    assert DetectResponse.model_validate(payload).model_dump(mode="json")["boxes"][0]["box"] == [1, 2, 3, 4]
    with pytest.raises(Exception):
        DetectResponse.model_validate({**payload, "boxes": [{**payload["boxes"][0], "type": "ssn"}]})


def test_three_label_forms_agree():
    text = "문의 홍길동 010-5555-0199"
    a = from_spans(text, [(3, 6, "PS_NAME"), (7, 20, "QT_MOBILE")], "kdpii")
    b = from_token_bio(["문의", "홍길동", "010-5555-0199"], ["O", "B-PS_NAME", "B-QT_MOBILE"], "kdpii")
    c = from_fragments([("문의 ", None), ("홍길동", "NAME"), (" ", None), ("010-5555-0199", "PHONE_NUM")], "spy")
    assert a.text == b.text == c.text == text
    assert a.spans == b.spans == c.spans == [(3, 6, "name"), (7, 20, "phone")]
    chars, tags = to_char_bio(a)
    assert len(chars) == len(tags) == len(text)
    assert tags[3:6] == ["B-name", "I-name", "I-name"] and bio_to_spans(tags) == a.spans


def test_multi_token_entity_becomes_one_span():
    ex = from_token_bio(["서울시", "강남구", "에서"], ["B-LC_ADDRESS", "I-LC_ADDRESS", "O"], "kdpii")
    assert ex.spans == [(0, 7, "address")]


def test_kdpii_zenodo_record_format():
    r = {"sentence": "새마을 8667-2735-3730-7로 해주세요. 키 180",
         "PII_set": [{"form": "8667-2735-3730-7", "label": "QT_ACCOUNT_NUMBER", "begin": 4, "end": 20},
                     {"form": "180", "label": "QT_LENGTH", "begin": 31, "end": 34}]}
    ex = next(load("kdpii", [r], "evaluate"))
    assert ex.spans == [(4, 20, "account")]
    assert ex.text[4:20] == "8667-2735-3730-7"


def test_unknown_label_is_loud_and_dropped_label_is_silent():
    with pytest.raises(KeyError):
        map_label("kdpii", "B-NOT_A_LABEL")
    assert map_label("ai4privacy", "DATE") is None


def test_eval_only_datasets_cannot_be_opened_for_training():
    for name in ("kdpii", "spy", "evalset500"):
        with pytest.raises(PermissionError):
            check_role(name, "train")
    with pytest.raises(PermissionError):
        load("spy", [], "train")
    assert list(load("spy", [{"fragments": [("a", None)]}], "evaluate"))[0].text == "a"


def test_synth_spans_point_at_generated_values():
    f = Fakes(3)
    for kind in TEMPLATES:
        for _ in range(20):
            s = make_sample(f, kind)
            assert s.spans and spans_to_bio(s.text, s.spans)
            for a, b, _typ in s.spans:
                assert s.text[a:b].strip() == s.text[a:b] != ""


def test_holdout_templates_never_reach_train_split():
    f = Fakes(5)
    for kind in TEMPLATES:
        assert template_ids(kind, "train") and template_ids(kind, "holdout")
    for _ in range(300):
        assert not HOLDOUT.intersection(make_sample(f, split="train").templates)
        assert set(make_sample(f, split="holdout").templates) <= HOLDOUT
    with pytest.raises(PermissionError):
        assert_no_holdout(["terminal/0", sorted(HOLDOUT)[0]])


def test_split_all_keeps_previous_sampling():
    a, b = make_sample(Fakes(7), "ide"), make_sample(Fakes(7), "ide", split="all")
    assert a.text == b.text and a.templates == b.templates


def test_db_pass_counts_as_secret_keyword():
    text = "DB_PASS=summer2024!"
    s = text.index("summer")
    assert extract(text, s, len(text))[FEATURE_NAMES.index("dist_secret_kw")] < 5


def test_ocr_noise_preserves_length_so_labels_stay_aligned():
    text = "비밀번호는 summer2024! 이고 연락처는 010-5555-0199 입니다" * 5
    noisy = ocr_noise(text, rate=0.3, seed=1)
    assert len(noisy) == len(text) and noisy != text


def test_labels_transfer_onto_noisy_ocr_text():
    src = "DB_PASS=summer2024!\n담당 홍길동"
    ocr = "DB_PASS=summer2O24!\n담당 홍길동"
    s = src.index("summer")
    assert transfer_spans(src, [(s, s + 11, "password")], ocr) == ([(s, s + 11, "password")], 0)
    assert transfer_spans(src, [(s, s + 11, "password")], "담당 홍길동")[1] == 1  # OCR이 통째로 놓침


def test_union_marks_both_and_masking_type_wins():
    merged = merge_spans([Span(start=0, end=10, type="hash_or_id", confidence=0.9, source="rule"),
                          Span(start=2, end=12, type="api_key", confidence=0.6, source="model")])
    assert [(m.start, m.end, m.type, m.source) for m in merged] == [(0, 12, "api_key", "both")]


def test_modes_and_stage1_hook():
    text = "서버 비번 summer2024! 이야\ntrace 3f2b8c1e-9a4d-4e7b-8c21-7d4e5f6a8b90"
    s = text.index("summer")
    assert not [sp for sp in detect([text], mode="rules")]
    fake_stage1 = lambda texts, preset: [[Span(block=0, start=s, end=s + 11, type="password", confidence=0.8,
                                               source="model")]]
    got = detect([text], mode="full", stage1=fake_stage1)
    # full은 구조 기반 후보 생성기도 켜므로 "비번 X" 자리를 룰도 잡는다 → 모델과 합쳐져 source=both
    assert [(sp.type, sp.source) for sp in got if sp.type == "password"] == [("password", "both")]
    assert [sp.type for sp in detect([text], mode="rules+struct")] == ["password"]  # 강화판 룰은 혼자서도 잡는다
    assert [sp.type for sp in got if sp.rule_id == "entropy"] == ["hash_or_id"]  # UUID는 마스킹 대상이 아니다


def test_merge_keeps_model_coverage_beyond_a_precise_rule_span():
    # 모델이 두 시크릿을 한 스팬으로 덮고, 룰이 앞쪽 하나만 정확히 잡은 경우 — 뒤쪽 커버리지가 사라지면 안 된다
    text = "DB_PASS=abc12345 DATABASE_URL=postgres://u:p@h/db"
    rule = Span(block=0, start=8, end=16, type="password", confidence=0.7, source="rule", rule_id="struct-assign")
    model = Span(block=0, start=8, end=len(text), type="connection_string", confidence=0.9, source="model")
    got = merge_spans([rule, model])
    assert (got[0].start, got[0].end, got[0].type) == (8, 16, "password")   # 룰 경계 유지
    assert got[1].start >= 16 and got[1].end == len(text) and got[1].source == "model"  # 나머지는 남는다


def test_stage2_drops_private_key_without_pem_header():
    from pixelclean.detect.filter import stage2
    body = "QmFzZTY0IGxvb2tpbmcgbGluZSB0aGF0IGlzIG5vdCBhIGtleQ=="
    model_span = Span(block=0, start=0, end=len(body), type="private_key", confidence=0.9, source="model")
    assert [sp.type for sp in stage2(body, [model_span])] == ["hash_or_id"]            # 헤더 없음 → 보조 클래스
    with_header = f"-----BEGIN RSA PRIVATE KEY-----\n{body}"
    s = with_header.index(body)
    kept = stage2(with_header, [model_span.model_copy(update={"start": s, "end": s + len(body)})])
    assert [sp.type for sp in kept] == ["private_key"]                                 # 헤더 있음 → 유지


def test_span_matching_80_percent_and_zero_leak():
    c = Counts()
    c.add([(0, 10, "password")], [(0, 8, "api_key")])      # 80% 덮음 → 누출 아님 (타입은 틀림)
    c.add([(0, 10, "password")], [(0, 7, "password")])     # 70% → 미탐
    c.add([(0, 10, "hash_or_id")], [(0, 10, "api_key")])   # 보조 클래스를 가리면 오탐
    s = c.summary()
    assert s["miss_rate"] == 0.5 and s["zero_leak_rate"] == pytest.approx(2 / 3)
    assert s["fp_rate"] == pytest.approx(1 / 3) and s["fp_sources"] == {"hash_or_id": 1}
    assert s["type_accuracy"] == 0.0


def test_pixel_metrics_and_kappa():
    assert box_iou((0, 0, 10, 10), (5, 0, 10, 10)) == pytest.approx(1 / 3)
    assert box_coverage((0, 0, 10, 10), [(0, 0, 5, 10), (5, 0, 5, 10)]) == 1.0  # 라인별 박스 합집합
    assert pixel_scores([(0, 0, 10, 10)], [(-2, -1, 14, 12)])["iou_ge_0.3"] == 1.0  # 과대 마스킹 허용
    assert cohen_kappa(list("OOBBI"), list("OOBBI")) == 1.0
    assert cohen_kappa(list("OOOO") + list("BBBB"), list("OOBB") + list("OOBB")) == 0.0


def test_evalset_label_finds_wrapped_value_and_ignores_others():
    from pixelclean.data.evalset_label import label_image
    from pixelclean.schema import TextLine
    jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcDEFghiJKLmnoPQRstuVWXyz012345"
    lines = [TextLine(text="DB_PASS=Summer@2024!", box=(0, 0, 200, 10)),
             TextLine(text="Authorization: Bearer " + jwt[:40], box=(0, 20, 620, 10)),
             TextLine(text=jwt[40:], box=(0, 40, 380, 10)),
             TextLine(text="commit 1f3a9c0", box=(0, 60, 140, 10))]
    values = {"v0": [("password", "Summer@2024!")], "v1": [("token", jwt)], "v2": [("password", "winter_77#")]}
    boxes = label_image(lines, values)
    assert [(b["span_id"], b["box"][1]) for b in boxes] == [("v0", 0), ("v1", 20), ("v1", 40)]
    assert boxes[0]["box"][0] == 80.0   # "DB_PASS=" 8글자 뒤


def test_evalset_label_short_wrapped_prefix_counts():
    """카톡 말풍선: 'postgresql://'(짧은 앞조각)과 나머지가 다른 줄 — 앞조각을 합쳐야 80%를 넘는다."""
    from pixelclean.data.evalset_label import label_image
    from pixelclean.schema import TextLine
    conn = "postgresql://jason64:Hello734#@10.0.3.17:27017/app"
    lines = [TextLine(text="접속은 postgresql://", box=(0, 0, 230, 30)),
             TextLine(text="jason64:Hello734#@10.0.3.17:27017/app 로", box=(0, 33, 520, 30))]
    boxes = label_image(lines, {"v0": [("connection_string", conn)]})
    assert sorted(b["box"][1] for b in boxes) == [0, 33]


def test_evalset_label_ignores_short_fragment_matches_when_value_is_whole_on_a_line():
    # `sarang59`의 `ran` 세 글자가 다른 줄 `transform`에도 맞아 박스가 생기던 버그 (v4oss, 2026-11-03)
    from pixelclean.data.evalset_label import label_image
    from pixelclean.schema import TextLine
    lines = [TextLine(text='password = "sarang59"', box=(0, 0, 210, 20)),
             TextLine(text="def _transform_url(", box=(0, 40, 190, 20)),
             TextLine(text='"""Transform and replace netloc', box=(0, 80, 310, 20))]
    boxes = label_image(lines, {"v0": [("password", "sarang59")]})
    assert len(boxes) == 1 and boxes[0]["box"][1] == 0


def test_agreement_verdicts():
    from pixelclean.eval.agreement import compare
    sp = lambda typ, *boxes: {"type": typ, "text": "x", "boxes": list(boxes)}
    a = [sp("api_key", (0, 0, 100, 10)), sp("password", (0, 20, 50, 10)), sp("token", (0, 40, 50, 10))]
    b = [sp("api_key", (0, 0, 100, 10)), sp("password", (0, 20, 20, 10)), sp("hash_or_id", (0, 40, 50, 10)),
         sp("password", (0, 60, 10, 10))]
    assert sorted(v for v, _, _ in compare(a, b)) == sorted(["일치", "범위 다름", "타입 다름", "B만"])


def test_redteam_check_flags_missing_and_mismatched_labels(tmp_path):
    import json
    from pixelclean.eval.redteam_check import check
    box = lambda sid, typ, text: {"id": sid, "span_id": sid, "type": typ, "box": [0, 0, 10, 10], "text": text}
    (tmp_path / "rtA_001.png").write_bytes(b"")
    (tmp_path / "rtA_001.json").write_text(json.dumps({"image": {"file": "rtA_001.png"}, "boxes": [
        box("s0", "password", "Qw8!x"), box("s1", "token", "abc def"), box("s2", "api_key", "extra"),
        box("s3", "email", "a@b.c")]}), encoding="utf-8")
    (tmp_path / "rtA_002.png").write_bytes(b"")
    (tmp_path / "values.tsv").write_text("file\ttype\tvalue\nrtA_001.png\tpassword\tQw8!x\n"
                                         "rtA_001.png\tapi_key\tabcdef\nrtA_001.png\ttoken\tmissing1\n", encoding="utf-8")
    got = check(tmp_path)
    assert any("rtA_002.png: 라벨 JSON 없음" in p for p in got)
    assert any("타입 다름" in p and "abcdef" in p for p in got)      # 공백 무시하고 맞춘 뒤 타입 비교
    assert any("넣었는데 라벨 없음" in p and "missing1" in p for p in got)
    assert any("값 목록에 없는 가림 라벨" in p and "extra" in p for p in got)
    assert any("허용 밖 타입 email" in p for p in got)
    assert not any("Qw8!x" in p for p in got)


def test_wilson_interval_and_substring_edit_distance():
    from pixelclean.eval.metrics import masked_area, substring_edit_distance, wilson
    lo, hi = wilson(0, 107)
    assert lo == 0.0 and 0.03 < hi < 0.04
    lo, hi = wilson(1, 13)
    assert lo < 0.02 and hi > 0.33
    assert substring_edit_distance("ghp_abc", "token=ghp_abc;") == 0
    assert substring_edit_distance("ghp_abc", "token=ghp abc;") == 1
    assert substring_edit_distance("ghp_abc", "token=ghpabc;") == 1      # 탈락
    assert substring_edit_distance("ghp_abc", "token=ghp__abc;") == 1     # 삽입
    assert substring_edit_distance("abcdef", "xxabXdYfxx") == 2
    assert substring_edit_distance("abc", "") == 3
    assert substring_edit_distance("비번abc", "값 비번abd") == 1
    assert masked_area((10, 10), [(0, 0, 5, 10)]) == (0.5, 0.5)
    assert masked_area((10, 10), [(0, 0, 5, 10)], keep=[(0, 0, 5, 5)]) == (0.5, 0.25)
    assert masked_area((10, 10), [(-5, 0, 3, 10), (8, -4, 9, 2)]) == (0.0, 0.0)   # 화면 밖 박스가 줄 전체로 번지지 않는다
    assert masked_area((10, 10), [(-2, 0, 4, 10)]) == (0.2, 0.2)


def test_ocr_read_joins_wrapped_value_and_counts_errors():
    from pixelclean.eval.evalset import ocr_read
    from pixelclean.schema import TextLine
    lines = [TextLine(text="TOKEN=abcd", box=(0, 0, 100, 10)), TextLine(text="efgh", box=(0, 12, 40, 10)),
             TextLine(text="other", box=(0, 50, 40, 10))]
    wrapped = [{"box": [60, 0, 40, 10], "text": "abcdefgh"}, {"box": [0, 12, 40, 10], "text": "abcdefgh"}]
    assert ocr_read(lines, wrapped) == (True, True, 0, 8)
    assert ocr_read(lines, [{"box": [60, 0, 40, 10], "text": "abcd"}])[:2] == (True, True)
    assert ocr_read(lines, [{"box": [60, 0, 40, 10], "text": "abXd"}])[1:3] == (False, 1)
    assert ocr_read(lines, [{"box": [0, 80, 40, 10], "text": "zzzz"}]) == (False, False, 4, 4)
    assert ocr_read(lines, [{"box": [60, 0, 40, 10], "text": "  "}]) is None   # 빈 값은 OCR 통계에 넣지 않는다


def test_ocr_read_keeps_repeated_pem_lines_and_row_order():
    from pixelclean.eval.evalset import ocr_read
    from pixelclean.schema import TextLine
    # PEM처럼 줄마다 라벨한 값: 두 줄의 글자가 같아도 지우지 않는다 (A, B, B, C)
    pem = [TextLine(text=t, box=(0, 12 * i, 40, 10)) for i, t in enumerate(["AAAA", "BBBB", "BBBB", "CCCC"])]
    gold = [{"box": [0, 12 * i, 40, 10], "text": t} for i, t in enumerate(["AAAA", "BBBB", "BBBB", "CCCC"])]
    assert ocr_read(pem, gold) == (True, True, 0, 16)
    # 같은 행의 두 조각이 1px 어긋나도 왼쪽부터 잇는다
    row = [TextLine(text="5678", box=(50, 0, 40, 10)), TextLine(text="KEY=1234", box=(0, 1, 50, 10))]
    assert ocr_read(row, [{"box": [30, 0, 60, 10], "text": "12345678"}])[:3] == (True, True, 0)


def test_ocr_cache_roundtrip_rejects_other_config(tmp_path):
    import pytest
    from pixelclean.eval.evalset import load_cache, save_cache
    from pixelclean.schema import TextLine
    path = tmp_path / "c.json"
    save_cache(path, {"rec_lang": "korean", "det_limit": "0", "engine": "rapid[korean]"},
               {"abc": [TextLine(text="x", box=(0, 0, 1, 1), char_boxes=[(0.0, 1.0)])]})
    meta, lines = load_cache(path, {"rec_lang": "korean", "det_limit": "0"})
    assert meta["engine"] == "rapid[korean]" and lines["abc"][0].char_boxes == [(0.0, 1.0)]
    with pytest.raises(SystemExit):
        load_cache(path, {"rec_lang": "en", "det_limit": "0"})


def test_load_engine_reads_env_and_rejects_unknown_names(monkeypatch):
    import pytest
    from pixelclean.ocr.engine import load_engine
    monkeypatch.setenv("PIXELCLEAN_OCR", "tesseract")
    with pytest.raises(ValueError):
        load_engine()               # 이름을 안 주면 환경변수를 따른다 — 예전에는 조용히 auto로 떴다
    with pytest.raises(ValueError):
        load_engine("nope")


def test_redteam_check_counts_duplicate_values_and_surplus_pem(tmp_path):
    import json
    from pixelclean.eval.redteam_check import check
    box = lambda sid, typ, text: {"id": sid, "span_id": sid, "type": typ, "box": [0, 0, 10, 10], "text": text}
    for stem, boxes in (("a", [box("s0", "password", "Qw8!x")]),                                  # 두 번 넣고 한 곳만 라벨
                        ("b", [box("s0", "password", "Qw8!y"), box("s1", "password", "Qw8!y")]),  # 두 번 넣고 둘 다 라벨
                        ("c", [box("s0", "private_key", "MIIE"), box("s1", "private_key", "MIIF")])):  # 키 하나에 스팬 둘
        (tmp_path / f"{stem}.png").write_bytes(b"")
        (tmp_path / f"{stem}.json").write_text(json.dumps({"image": {"file": f"{stem}.png"}, "boxes": boxes}), encoding="utf-8")
    (tmp_path / "values.tsv").write_text("file\ttype\tvalue\na.png\tpassword\tQw8!x\na.png\tpassword\tQw8!x\n"
                                         "b.png\tpassword\tQw8!y\nb.png\tpassword\tQw8!y\nc.png\tprivate_key\tPEM\n",
                                         encoding="utf-8")
    got = check(tmp_path)
    assert [p for p in got if p.startswith("a.png")] == ["a.png: 넣었는데 라벨 없음 — password Qw8!x"]
    assert not [p for p in got if p.startswith("b.png")]
    assert [p for p in got if p.startswith("c.png")] == ["c.png: 값 목록에 없는 private_key 라벨 1개"]
