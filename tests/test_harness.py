"""scripts/harness.py — 동결·봉인·1회 측정 규칙의 판정 로직 (git·OCR 없이)."""
import importlib.util
import io
import json
import sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("harness", Path(__file__).resolve().parent.parent / "scripts" / "harness.py")
harness = importlib.util.module_from_spec(spec)
spec.loader.exec_module(harness)


def test_freeze_blocks_detector_change_under_the_frozen_version():
    changed = ["pixelclean/detect/pipeline.py"]
    assert harness.freeze_verdict([], "rules-v3.8.2", "rules-v3.8.2")[0]
    ok, msg = harness.freeze_verdict(changed, "rules-v3.8.2", "rules-v3.8.2")
    assert not ok and "동결 위반" in msg and "pipeline.py" in msg
    assert harness.freeze_verdict(changed, "rules-v3.8.2", "rules-v3.9")[0]            # 버전을 올리면 새 판이다
    assert harness.freeze_verdict(changed, "rules-v3.8.2", "rules-v3.8.2", unfreeze=True)[0]
    assert harness.rules_version('X = 1\nRULES_VERSION = "rules-v3.8.2"\n') == "rules-v3.8.2"


def test_sealed_set_is_reachable_only_through_eval_tools():
    sealed = harness.sealed_reason
    assert sealed("cat redteam/R1/real/values.tsv")
    assert sealed(r"type redteam\R2\real\data_01.json")     # 역슬래시 경로
    assert sealed("unzip -p data/redteam_200_labeled_2.zip real/values.tsv | head")
    assert sealed("C:/tmp/scratch/rt/R1/redteam_v3_labeled/R1/real/R1_real_001.png")            # 풀어 둔 사본
    assert sealed("python -m pixelclean.eval.evalset --dir redteam/R1/real --split all") is None
    assert sealed("python -m pixelclean.eval.redteam_check redteam/R2/attack") is None
    assert sealed("python scripts/harness.py redteam --set R1 --dir redteam/R1/real") is None
    assert sealed("unzip -l data/redteam_200_labeled_v3.zip") is None
    assert sealed("python -m pytest -q tests/test_data_eval.py") is None                        # redteam_check 테스트는 봉인 세트가 아니다
    assert sealed("cat docs/REDTEAM_GUIDE.md") is None


def _hook(monkeypatch, capsys, event):
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(event)))
    assert harness.pretool() == 0
    out = capsys.readouterr().out.strip()
    return json.loads(out)["hookSpecificOutput"]["permissionDecision"] if out else None


def test_pretool_asks_for_shell_and_denies_file_reads(monkeypatch, capsys):
    assert _hook(monkeypatch, capsys, {"tool_name": "Bash", "tool_input": {"command": "head redteam/R1/real/values.tsv"}}) == "ask"
    assert _hook(monkeypatch, capsys, {"tool_name": "Read", "tool_input": {"file_path": r"C:\repo\redteam\R1\real\a.png"}}) == "deny"
    assert _hook(monkeypatch, capsys, {"tool_name": "Grep", "tool_input": {"pattern": "ghp_", "path": "redteam/R2"}}) == "deny"
    assert _hook(monkeypatch, capsys, {"tool_name": "Bash", "tool_input": {"command": "ls pixelclean"}}) is None
    assert _hook(monkeypatch, capsys, {"tool_name": "Read", "tool_input": {"file_path": "docs/HANDOFF.md"}}) is None


def test_one_shot_ledger_counts_only_finished_runs_of_the_same_config(tmp_path):
    ledger = [{"labels": "aa", "variant": "primary", "status": "failed"},
              {"labels": "aa", "variant": "ocr-en", "status": "ok", "time": "t"}]
    assert harness.already_measured(ledger, "aa", "primary") is None       # 실패한 실행은 결과를 못 봤다
    assert harness.already_measured(ledger, "aa", "ocr-en")
    assert harness.already_measured(ledger, "bb", "ocr-en") is None        # 라벨이 바뀌면(새 버전) 다른 세트다
    (tmp_path / "b.json").write_text("{}", encoding="utf-8")
    d1 = harness.labels_digest(tmp_path)
    (tmp_path / "b.json").write_text('{"boxes": []}', encoding="utf-8")
    assert harness.labels_digest(tmp_path) != d1
