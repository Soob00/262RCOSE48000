# 하네스 — 규칙을 실행으로 강제하는 장치 (2026-11-30)

문서에만 있던 규칙 세 가지를 스크립트·훅·CI로 옮겼다. 사람이 기억해서 지키는 규칙은 마감 직전에 깨진다.
진입점은 하나다: [`scripts/harness.py`](../scripts/harness.py) (표준 라이브러리만 쓴다). 설정은 [`scripts/harness.json`](../scripts/harness.json).

## 처음 한 번 (클론마다)

```
git config core.hooksPath scripts/githooks     # 커밋 전 검사를 켠다
python scripts/harness.py status               # 지금 상태
```

## 세 가지 규칙

| 규칙 | 무엇을 막나 | 어디서 걸리나 | 푸는 법 |
| --- | --- | --- | --- |
| **동결** | 동결 태그(`harness.json`의 `freeze_tag`, 이 브랜치는 `freeze/rules-v3.13.1`, 옛 배포 후보 브랜치는 `freeze/rules-v3.8.3`)의 규칙 버전을 그대로 둔 채 탐지 코드(`pixelclean/detect`·`blocks`·`ocr`·`models`)를 바꾸는 커밋 | git pre-commit, CI(`check-freeze`), 봉인 세트 평가 직전 | `RULES_VERSION`을 올린다(새 판). 같은 판을 꼭 고쳐야 하면 `PIXELCLEAN_UNFREEZE=1` |
| **봉인** | 레드팀 세트(`redteam/`, `data/redteam_*.zip`과 그 사본)의 그림·값을 평가 도구 밖에서 읽는 것 | Claude Code 훅: 셸 명령은 사용자에게 묻고, Read·Grep·Glob은 거부. `permissions.deny`도 같이 건다 | 평가가 끝나 세트를 개발용으로 돌릴 때 `harness.json`의 `sealed_patterns`와 `.claude/settings.json`의 deny에서 뺀다 |
| **1회 측정** | 같은 라벨(해시)을 같은 구성으로 두 번 재는 것 | `harness.py redteam`의 장부 `out/rt_eval/ledger.jsonl` | 비교 실험은 `--variant <이름>`으로 따로 한 번씩. 다시 재야 하면 `--posthoc "사유"` — 사후 수치로 기록된다 |

그 밖에 pre-commit이 하는 일:

- 평가 데이터·OCR 캐시·실행 기록(`redteam/`, `out/`, `data/`, `runs.jsonl`, `.env`)은 `git add -f`로 올려도 막는다.
- 파이썬·yaml·toml 파일이 바뀌었으면 `pytest -q`를 돌린다(약 5~15초). 급하면 `PIXELCLEAN_SKIP_TESTS=1`.

## 봉인 세트 평가 (모델 담당)

```
# 주 KPI — 동결 기본 구성, 세트마다 한 번
python scripts/harness.py redteam --set R1 --dir redteam/R1/real
python scripts/harness.py redteam --set R2 --dir redteam/R2/real

# 공격 세트 — KPI에 섞지 않고 실패 유형 목록으로
python scripts/harness.py redteam --set R1 --dir redteam/R1/attack --kind attack

# 사전 등록한 비교 실험 — 구성 이름을 붙여 각각 한 번
python scripts/harness.py redteam --set R1 --dir redteam/R1/real --variant ocr-en --rec-lang en
```

실행 순서: 동결판 확인 → 구조 검사(`redteam_check`) → 평가(`eval.evalset`) → 보고서·덤프·장부 기록.
결과는 `out/rt_eval/<세트>_<종류>_<구성>.txt`(표)·`.jsonl`(화면별, 값 글자 없음)에, OCR 캐시는 같은 폴더에 남는다(git 제외).
실패한 실행은 결과를 못 봤으므로 "1회"로 세지 않는다.

## Claude Code 쪽 (`.claude/settings.json`)

| 장치 | 내용 |
| --- | --- |
| SessionStart 훅 | 세션을 열 때 `harness.py status --hook`이 브랜치·동결 상태·git 훅 여부·이미 잰 세트를 문맥에 넣는다 |
| PreToolUse 훅 | 봉인 세트 접근 검사(`harness.py pretool`) |
| `permissions.deny` | `Read(./redteam/**)`, `Read(./.env)` |
| `permissions.ask` | `git push*`는 항상 묻는다 (전역 규칙 "명시적으로 요청하기 전에는 push 금지"의 안전망) |

훅은 실수 방지용 걸쇠다. 명령을 꼬아 쓰면 지나갈 수 있으니 보안 경계로 믿지 않는다.
개인 설정은 `.claude/settings.local.json`(git 제외)에 둔다.

## CI (`.github/workflows/ci.yml`)

push·PR마다: 동결 검사 → `pytest -q`(OCR·GPU 없이) → 프론트 `tsc --noEmit`·`npm test`.
동결 태그가 원격에 없으면 동결 검사는 건너뛴다 — 태그도 같이 올려야 한다(`git push origin freeze/rules-v3.8.3`).

## 새 판을 동결할 때

1. `RULES_VERSION`을 올린 커밋을 만든다(회귀 수치를 커밋 메시지와 MODEL_CARD에 적는다).
2. `git tag -a freeze/<버전> <커밋>` → `scripts/harness.json`의 `freeze_tag`를 바꾼다.
3. REDTEAM_GUIDE 8절의 동결판·커밋을 고친다.
