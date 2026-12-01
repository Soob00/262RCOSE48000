# 픽셀클린 (PixelClean)

스크린샷을 붙여넣으면 API 키·비밀번호를 찾아 복원 불가능한 단색 박스로 가려 주는 로컬 도구.

```
스크린샷 → OCR → 후보 찾기(룰 · 구조 후보 · AI) → 판별(진짜만) → 박스 → 검수 화면 → 단색 PNG
```

## 역할별로 읽을 것 — 자기 줄만 보면 된다

| 담당 | 읽을 것 | 작업 폴더 |
| --- | --- | --- |
| **프론트** | [docs/FRONTEND_REQUEST.md](docs/FRONTEND_REQUEST.md) — 뭘 만들지, API 응답, 화면 기능 순서 | `frontend/` (비어 있음, 새로 만든다) |
| **백엔드** | [docs/contracts.md](docs/contracts.md) — API 계약. 할 일은 `span_id` 채우기 → `/meta` → `rule_id` 순서 | `pixelclean/server/`, `pixelclean/blocks/`, `pixelclean/schema.py` |
| **데이터** | [evalset/README.md](evalset/README.md) — 실제 화면 평가셋 만드는 법 · 템플릿은 `pixelclean/data/synth/templates.py` 끝에만 추가 | `evalset/`, `pixelclean/data/synth/` |
| **AI** | [docs/HANDOFF.md](docs/HANDOFF.md) — 수치·실험 기록·지뢰 (길다. AI 담당만) | `pixelclean/detect/`, `pixelclean/eval/`, `scripts/gpu_run.sh` |

전체 일정과 역할은 팀 계획 문서(Claude Docs 링크는 팀 채팅에). 서로 만나는 지점은 둘: 백엔드 ↔ 프론트 = `docs/contracts.md`, 백엔드 ↔ AI = `pixelclean/detect/pipeline.py::detect()`(텍스트 블록 → 스팬, 순수 함수).

## 실행 (Windows, GPU 불필요, 5분)

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[ocr,server,synth,dev]"
.venv\Scripts\python -m pytest -q                                        # 292 passed, 3 skipped 나오면 정상 (2026-10-28, v3.7)
.venv\Scripts\python -m uvicorn pixelclean.server.app:app --port 8000   # 첫 실행 때 OCR 모델 자동 다운로드
```

- 뜨면 `http://localhost:8000/health` → `{"ok": true, ...}`. 프론트는 `POST /detect`에 이미지를 보내면 박스를 받는다(형식은 FRONTEND_REQUEST 2절).
- 터미널 시연: `.venv\Scripts\python scripts\demo.py --noise` — 룰 / 룰+구조 후보 / 전체가 같은 텍스트에서 뭘 잡는지.
- 서버 없이 이미지 하나 가리기: `.venv\Scripts\python -m pixelclean.cli mask shot.png` → `shot.masked.png` (단색 박스, 새 캔버스. `scan`은 박스 목록 JSON).
- 탐지기 성능·정책·한계: [docs/MODEL_CARD.md](docs/MODEL_CARD.md) (2026-10-28, v3.7). 10-22 이후 바뀐 것과 수치 요약: [docs/REPORT_2026-10-28.md](docs/REPORT_2026-10-28.md).
- 시연 이미지: `demo/*.png` (전부 가짜 값).

## 모두가 지킬 것

- **실제 키·비밀번호·개인정보를 코드·테스트·이미지·git에 넣지 않는다.** 가짜 값은 `python -c "from pixelclean.data.synth.fakes import Fakes; f=Fakes(); print(f.github_pat(), f.password())"`.
- 마스킹은 단색 박스만(블러·모자이크 금지). 내보내기는 새 캔버스에 재인코딩. 이미지·OCR 텍스트는 어디에도 저장하지 않는다.
- 평가용 데이터(실제 평가셋 등)는 학습에 쓰지 않는다 — 코드가 막는다(`pixelclean/data/loaders.check_role`).
- 커밋 전 `pytest -q` 통과. 클론한 뒤 한 번 `git config core.hooksPath scripts/githooks`를 실행하면 커밋할 때 자동으로 돈다(동결·커밋 금지 파일 검사 포함, [docs/HARNESS.md](docs/HARNESS.md)).

## 폴더

```
pixelclean/          파이썬 패키지 — ocr/ blocks/ server/(백엔드) · detect/ data/ eval/(AI) · schema.py taxonomy.yaml config/
frontend/            프론트 (담당자 신규 작성)
evalset/             실제 화면 평가셋 (내용은 git 제외)
docs/                FRONTEND_REQUEST · contracts · HANDOFF · MODEL_CARD · REPORT · RELATED_WORK
models/              기본 판별기 stage2_lgbm.txt (다른 모델 파일은 git 제외)
demo/  scripts/  tests/
```

## AI 담당용 명령 (다른 담당은 안 봐도 됨)

| 작업 | 명령 |
| --- | --- |
| 텍스트 ablation 표 (홀드아웃) | `python -m pixelclean.eval.ablation --n 300 --noise 0.03 --split holdout` |
| 이미지 E2E | `python -m pixelclean.eval.e2e --n 50` |
| 합성 학습셋 (렌더 → OCR → 라벨) | `python -m pixelclean.data.synth.build --n 5000 --split train --out data/synth_v1.jsonl` |
| 판별기 재학습 (MSR 창 + 절차적 합성, v3.1) | `PIXELCLEAN_MSR_WINDOWS=<창 폴더> python -m pixelclean.detect.filter.train_v3 --msr-dir <창 폴더> --out models/stage2_lgbm.txt --num-leaves 31 --lr 0.1` |
| 문맥 모델 학습 (GPU 서버) | `bash scripts/gpu_run.sh setup / train / eval` |

판별 모듈만 쓰기(OCR 없이): `from pixelclean.detect.pipeline import detect; detect(["DB_PASS=...\n담당자 010-0000-0000"])`.
`pixelclean/detect/rules/gitleaks.toml`은 [gitleaks](https://github.com/gitleaks/gitleaks)(MIT) 기본 설정 사본이다.
