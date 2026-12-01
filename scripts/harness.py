"""프로젝트 하네스 — 문서에만 있던 규칙을 실행으로 강제한다 (docs/HARNESS.md). 표준 라이브러리만 쓴다(어느 파이썬으로도 돈다).

    python scripts/harness.py status                    # 지금 상태 (Claude 세션 시작 훅은 --hook)
    python scripts/harness.py check-freeze              # 동결판과 탐지 코드가 다른가 (CI)
    python scripts/harness.py pre-commit                # git pre-commit: 동결·커밋 금지 파일·테스트
    python scripts/harness.py pretool                   # Claude Code PreToolUse 훅 (stdin JSON): 봉인 세트 접근
    python scripts/harness.py redteam --set R1 --dir redteam/R1/real    # 봉인 세트 1회 평가 (같은 세트·구성은 두 번 못 돈다)

강제하는 규칙 셋:
  1) 동결: 동결 태그의 규칙 버전(RULES_VERSION)을 그대로 둔 채 탐지 코드를 바꾸는 커밋은 막는다. 고치려면 버전을 올린다.
  2) 봉인: 레드팀 세트의 그림·값은 평가 도구로만 읽는다. 다른 명령은 사용자에게 묻고, Read 도구는 막는다.
  3) 1회 측정: 봉인 세트 평가는 장부(out/rt_eval/ledger.jsonl)에 남고, 같은 라벨·같은 구성은 --posthoc 사유 없이 다시 못 돈다.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CFG = json.loads((ROOT / "scripts" / "harness.json").read_text(encoding="utf-8"))


def git(*args: str) -> tuple[int, str]:
    try:
        p = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        return p.returncode, p.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return 127, ""


def rules_version(source: str) -> str | None:
    m = re.search(r'^RULES_VERSION\s*=\s*"([^"]+)"', source, re.M)
    return m.group(1) if m else None


# ---- 1) 동결 ----

def freeze_verdict(changed: list[str], frozen_version: str | None, current_version: str | None,
                   unfreeze: bool = False) -> tuple[bool, str]:
    """동결판과 다른 탐지 파일 목록 → (통과, 설명). 버전을 올렸으면 새 판이므로 통과, 그대로면 동결 위반이다."""
    if not changed:
        return True, f"탐지 코드가 동결판({frozen_version})과 같다"
    if unfreeze:
        return True, f"PIXELCLEAN_UNFREEZE=1 — 동결을 풀고 진행한다 (바뀐 파일 {len(changed)}개)"
    if current_version != frozen_version:
        return True, f"새 규칙 버전 {current_version} (동결판 {frozen_version}과 탐지 코드가 다르다 — 봉인 세트 평가에는 못 쓴다)"
    return False, (f"동결 위반: 규칙 버전이 {frozen_version} 그대로인데 탐지 코드가 바뀌었다 — " + ", ".join(changed[:5])
                   + (" …" if len(changed) > 5 else "")
                   + "\n  고치려면 RULES_VERSION을 올리고(새 판) MODEL_CARD에 적는다. 정말 같은 판을 고쳐야 하면 PIXELCLEAN_UNFREEZE=1")


def frozen_state(staged: bool) -> tuple[bool, str, list[str]]:
    """staged=True: 지금 커밋하려는 변경만 본다(pre-commit). False: 동결 태그와 작업 폴더 전체를 비교한다(CI·평가 전 점검)."""
    tag = CFG["freeze_tag"]
    if git("rev-parse", "-q", "--verify", f"refs/tags/{tag}")[0] != 0:
        return True, f"동결 태그 {tag}가 이 저장소에 없다 — 동결 검사를 건너뛴다", []
    frozen = rules_version(git("show", f"{tag}:{CFG['version_file']}")[1])
    if staged:
        changed = [f for f in git("diff", "--cached", "--name-only", "--", *CFG["frozen_paths"])[1].splitlines() if f]
        current = rules_version(git("show", f":{CFG['version_file']}")[1])
    else:
        changed = [f for f in git("diff", "--name-only", tag, "--", *CFG["frozen_paths"])[1].splitlines() if f]
        current = rules_version((ROOT / CFG["version_file"]).read_text(encoding="utf-8"))
    ok, msg = freeze_verdict(changed, frozen, current, os.environ.get("PIXELCLEAN_UNFREEZE") == "1")
    return ok, msg, changed


# ---- 2) 봉인 ----

def sealed_reason(text: str) -> str | None:
    """명령·경로가 봉인 세트를 건드리는데 허용된 평가 도구가 아니면 사유를 돌려준다. 실수 방지용 걸쇠이지 보안 경계가 아니다."""
    norm = text.replace("\\", "/")
    hit = next((p for p in CFG["sealed_patterns"] if p in norm), None)
    if hit is None or any(a in norm for a in CFG["sealed_allowed"]):
        return None
    return (f"봉인된 레드팀 세트('{hit}')에 접근한다. 그림·값은 모델 담당이 열지 않는다(docs/REDTEAM_GUIDE.md 8절). "
            "평가는 `python scripts/harness.py redteam …`, 구조 검사는 `python -m pixelclean.eval.redteam_check`로만 한다.")


def pretool() -> int:
    try:
        event = json.loads(sys.stdin.read() or "{}")
    except json.JSONDecodeError:
        return 0
    tool, inp = event.get("tool_name", ""), event.get("tool_input") or {}
    if tool in ("Bash", "PowerShell"):
        reason, decision = sealed_reason(str(inp.get("command", ""))), "ask"
    else:   # Read·Grep·Glob: 파일 내용이 그대로 문맥에 들어온다 — 막는다
        reason = sealed_reason(" ".join(str(inp.get(k, "")) for k in ("file_path", "path", "pattern")))
        decision = "deny"
    if reason:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decision,
                                                 "permissionDecisionReason": reason}}, ensure_ascii=False))
    return 0


# ---- 3) 1회 측정 ----

def labels_digest(folder: Path) -> str:
    h = hashlib.sha256()
    for js in sorted(folder.glob("*.json")):
        h.update(js.name.encode() + js.read_bytes())
    return h.hexdigest()[:16]


def ledger_path() -> Path:
    return ROOT / CFG["eval_out"] / "ledger.jsonl"


def read_ledger() -> list[dict]:
    p = ledger_path()
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()] if p.exists() else []


def already_measured(ledger: list[dict], digest: str, variant: str) -> dict | None:
    """같은 라벨(digest)을 같은 구성(variant)으로 끝까지 잰 기록. 실패한 실행은 결과를 못 봤으므로 세지 않는다."""
    return next((e for e in ledger if e.get("labels") == digest and e.get("variant") == variant and e.get("status") == "ok"), None)


def redteam(args: argparse.Namespace) -> int:
    folder = (ROOT / args.dir).resolve() if not Path(args.dir).is_absolute() else Path(args.dir)
    if not folder.is_dir():
        print(f"폴더가 없다: {folder}")
        return 2
    tag = CFG["freeze_tag"]
    _, _, changed = frozen_state(staged=False)
    if git("rev-parse", "-q", "--verify", f"refs/tags/{tag}")[0] != 0 or changed:
        print(f"중단: 탐지 코드가 동결판({tag})과 다르다 — {', '.join(changed[:5]) or '태그 없음'}\n"
              "  봉인 세트는 동결판으로만 잰다. `git stash` 하거나 동결판을 체크아웃한 뒤 다시 실행한다.")
        return 2
    digest = labels_digest(folder)
    prior = already_measured(read_ledger(), digest, args.variant)
    if prior and not args.posthoc:
        print(f"중단: 이 세트(라벨 {digest})는 구성 '{args.variant}'로 이미 쟀다 — {prior['time']} · {prior['commit']} · {prior['report']}\n"
              "  실사용 세트는 한 번만 잰다(REDTEAM_GUIDE 8절). 다른 구성 비교는 --variant <이름>, 다시 재야 하면 --posthoc \"사유\" "
              "(그 수치는 독립 평가가 아니라 사후 수치로 기록된다).")
        return 2
    py = sys.executable
    check = subprocess.run([py, "-m", "pixelclean.eval.redteam_check", str(folder)], cwd=ROOT, capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
    if check.returncode != 0:
        n = len(check.stdout.strip().splitlines())
        print(f"중단: 구조 검사(redteam_check)에서 문제 {n}건 — 라벨을 고친 새 버전을 받아야 한다. (값이 섞여 있어 내용은 출력하지 않는다)")
        return 2
    out = ROOT / CFG["eval_out"]
    out.mkdir(parents=True, exist_ok=True)
    stem = f"{args.set}_{args.kind}_{args.variant}"
    ocr = args.rec_lang or "default"
    cmd = [py, "-m", "pixelclean.eval.evalset", "--dir", str(folder), "--split", "all", "--dump", str(out / f"{stem}.jsonl"),
           "--ocr-cache", str(out / f"{args.set}_{args.kind}_ocr-{ocr}.json"), *(["--rec-lang", args.rec_lang] if args.rec_lang else []),
           *args.extra]
    print(f"[{args.set}/{args.kind}] 라벨 {digest} · 구성 {args.variant} · 동결판 {tag}" + (f" · 사후({args.posthoc})" if args.posthoc else ""))
    run = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
                         env={**os.environ, **{k: v for k, v in (kv.split("=", 1) for kv in args.env)}})
    report = out / f"{stem}.txt"
    report.write_text(run.stdout + ("\n--- stderr ---\n" + run.stderr[-4000:] if run.returncode else ""), encoding="utf-8")
    print(run.stdout)
    with ledger_path().open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "set": args.set, "kind": args.kind, "variant": args.variant,
                             "labels": digest, "dir": args.dir, "freeze_tag": tag, "commit": git("rev-parse", "--short", "HEAD")[1],
                             "ocr": ocr, "env": args.env, "extra": args.extra, "posthoc": args.posthoc,
                             "status": "ok" if run.returncode == 0 else "failed", "report": report.relative_to(ROOT).as_posix()},
                            ensure_ascii=False) + "\n")
    if run.returncode:
        print(f"평가가 실패했다(종료 코드 {run.returncode}) — {report}. 실패한 실행은 '1회'로 세지 않는다.")
    return run.returncode


# ---- 상태·커밋 훅 ----

def status_lines() -> list[str]:
    ok, msg, _ = frozen_state(staged=False)
    hooks = git("config", "core.hooksPath")[1]
    ledger = [e for e in read_ledger() if e.get("status") == "ok"]
    lines = [f"브랜치 {git('branch', '--show-current')[1]} · HEAD {git('rev-parse', '--short', 'HEAD')[1]} · 동결 태그 {CFG['freeze_tag']}",
             ("동결: " if ok else "동결 위반: ") + msg.splitlines()[0],
             "git 훅: " + ("켜짐" if hooks == "scripts/githooks" else "꺼짐 — `git config core.hooksPath scripts/githooks`로 켠다"),
             "봉인 세트 측정: " + (", ".join(f"{e['set']}/{e['kind']}/{e['variant']}({e['time'][:10]}{', 사후' if e.get('posthoc') else ''})"
                                       for e in ledger) or "아직 없음 — 실사용 세트는 동결판으로 한 번만 잰다")]
    return lines


def pre_commit() -> int:
    ok, msg, _ = frozen_state(staged=True)
    print("[harness] " + msg)
    if not ok:
        return 1
    staged = [f for f in git("diff", "--cached", "--name-only", "--diff-filter=ACMR")[1].splitlines() if f]
    banned = [f for f in staged if any(f == b or (b.endswith("/") and f.startswith(b)) for b in CFG["never_commit"])]
    if banned:
        print("[harness] 커밋 금지 경로(평가 데이터·OCR 캐시·실행 기록): " + ", ".join(banned[:5]) + "\n  `git restore --staged <파일>`로 뺀다")
        return 1
    if os.environ.get("PIXELCLEAN_SKIP_TESTS") == "1" or not any(f.endswith(".py") or f.endswith(".yaml") or f.endswith(".toml") for f in staged):
        return 0
    try:
        import pytest  # noqa: F401
    except ImportError:
        print("[harness] 이 파이썬에 pytest가 없어 테스트를 건너뛴다 (.venv를 만들면 커밋 전에 자동으로 돈다)")
        return 0
    run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider"], cwd=ROOT, capture_output=True, text=True,
                         encoding="utf-8", errors="replace")
    tail = run.stdout.strip().splitlines()[-1] if run.stdout.strip() else ""
    print("[harness] pytest: " + tail)
    if run.returncode:
        print("\n".join(run.stdout.strip().splitlines()[-25:]))
        print("[harness] 테스트가 깨진 채로는 커밋하지 않는다 (급하면 PIXELCLEAN_SKIP_TESTS=1)")
    return run.returncode


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):   # Windows 콘솔(cp949)에서도 한글·기호가 깨지지 않게
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status").add_argument("--hook", action="store_true", help="Claude Code SessionStart 훅 출력(JSON)")
    sub.add_parser("check-freeze")
    sub.add_parser("pre-commit")
    sub.add_parser("pretool")
    rt = sub.add_parser("redteam", help="봉인 세트 1회 평가")
    rt.add_argument("--set", required=True, help="세트 이름 (R1, R2)")
    rt.add_argument("--dir", required=True, help="그림·라벨 폴더 (redteam/R1/real)")
    rt.add_argument("--kind", default="real", choices=["real", "attack"])
    rt.add_argument("--variant", default="primary", help="구성 이름. primary = 동결 기본 구성(주 KPI). 비교 실험은 ocr-en, ko-rules-off …")
    rt.add_argument("--rec-lang", help="OCR 인식 모델 언어 (비교 실험)")
    rt.add_argument("--env", action="append", default=[], metavar="K=V", help="평가에 넘길 환경변수 (비교 실험)")
    rt.add_argument("--posthoc", metavar="사유", help="이미 잰 세트를 다시 잰다 — 사후 수치로 기록된다")
    rt.add_argument("extra", nargs="*", help="-- 뒤는 eval.evalset에 그대로 넘긴다")
    args = ap.parse_args(argv)
    if args.cmd == "status":
        lines = status_lines()
        if args.hook:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext":
                              "PixelClean 하네스 상태 (scripts/harness.py status):\n- " + "\n- ".join(lines)}}, ensure_ascii=False))
        else:
            print("\n".join(lines))
        return 0
    if args.cmd == "check-freeze":
        ok, msg, _ = frozen_state(staged=False)
        print(msg)
        return 0 if ok else 1
    if args.cmd == "pre-commit":
        return pre_commit()
    if args.cmd == "pretool":
        return pretool()
    return redteam(args)


if __name__ == "__main__":
    sys.exit(main())
