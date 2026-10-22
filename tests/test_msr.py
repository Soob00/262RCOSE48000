"""MSR 2026 로더·평가기 — 실제 데이터 없이 가짜 값으로 만든 CSV로만 검사한다."""
import csv

import pytest

from pixelclean.data.loaders.msr import Candidate, locate, read_candidates
from pixelclean.data.synth.fakes import Fakes
from pixelclean.eval.msr import evaluate, prf


def _write(path, rows):
    with path.open("w", encoding="utf-8", newline="") as fp:
        w = csv.DictWriter(fp, fieldnames=["candidate_string", "text", "label"])
        w.writeheader()
        w.writerows(rows)


def test_reads_candidates_and_locates_offsets(tmp_path):
    f = Fakes(11)
    key, pw = f.aws_access_key(), f.password()
    p = tmp_path / "test.csv"
    _write(p, [
        {"candidate_string": key, "text": f"my config:\r\naws_access_key_id = {key}\r\n", "label": 1},
        {"candidate_string": "YOUR_API_KEY_HERE", "text": "export API_KEY=YOUR_API_KEY_HERE", "label": 0},
        {"candidate_string": f'"{pw}"', "text": f"password: {pw}", "label": 1},   # 따옴표 차이도 찾는다
        {"candidate_string": "not-in-text-at-all", "text": "nothing here", "label": 0},
    ])
    cands, unlocated = read_candidates(p, "evaluate")
    assert unlocated == 1 and len(cands) == 3
    for c in cands:
        assert "\r" not in c.text and c.text[c.start:c.end].strip("\"'") in (key, "YOUR_API_KEY_HERE", pw)


def test_roles_block_training_on_test_files(tmp_path):
    for name, bad_purpose in (("test.csv", "train"), ("test_wild.csv", "train"), ("train.csv", "evaluate")):
        p = tmp_path / name
        _write(p, [])
        with pytest.raises(PermissionError):
            read_candidates(p, bad_purpose)


def test_locate_prefers_exact_then_stripped_then_whitespace_insensitive():
    assert locate("a=xyz", "xyz") == (2, 5)
    assert locate("a=xyz", " xyz ") == (2, 5)
    assert locate("a=xyz", "qqq") is None
    text = "token:\n  ghp_ABCD\n  EFGH1234"            # 본문은 줄바꿈으로 감싸임
    s, e = locate(text, "ghp_ABCD EFGH1234")           # 후보는 공백으로 정규화돼 있음
    assert text[s:e].replace("\n", "").replace(" ", "") == "ghp_ABCDEFGH1234"
    assert locate("a=xyz", "x y") is None              # 너무 짧은 후보는 공백 무시 매칭을 안 한다


def test_evaluate_runs_without_models_and_counts_match():
    f = Fakes(5)
    key = f.aws_access_key()
    cands = [
        Candidate(f"AWS_ACCESS_KEY_ID={key}", 18, 18 + len(key), 1),
        Candidate("API_KEY=YOUR_API_KEY_HERE", 8, 25, 0),
    ]
    res = evaluate(cands, stage2_models={"heur": None})
    assert set(res) == {"entropy", "rules", "heur"}
    for r in res.values():
        assert r["tp"] + r["fp"] + r["fn"] + r["tn"] == 2
    assert res["rules"]["tp"] == 1 and res["rules"]["fp"] == 0  # AKIA 룰은 잡고, 플레이스홀더는 룰에 안 걸린다
    noisy = evaluate(cands, noise=0.3, seed=1, stage2_models={"heur": None})
    assert all(r["tp"] + r["fp"] + r["fn"] + r["tn"] == 2 for r in noisy.values())  # 노이즈가 오프셋을 깨지 않는다


def test_prf_handles_empty():
    r = prf([])
    assert r["precision"] == 0 and r["recall"] == 0 and r["f1"] == 0
