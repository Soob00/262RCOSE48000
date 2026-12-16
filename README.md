# 픽셀클린 (PixelClean)

스크린샷에서 API 키·비밀번호를 찾아 단색 박스로 가리는 로컬 도구입니다. 여러 장을 선택하면 순서대로 검사합니다. 사진별로 가릴 영역을 확인한 뒤 PNG로 저장하거나 복사할 수 있습니다.

기본 설정(`PIXELCLEAN_SCOPE=mvp`)에서는 개발 시크릿만 탐지합니다. 이메일·전화번호 등 개인정보도 검사하려면 `PIXELCLEAN_SCOPE=all`로 서버를 시작하세요. 작거나 흐린 글씨는 편집 화면의 점선 영역을 직접 확인하세요.

```
스크린샷 → OCR → 후보 찾기(룰 · 구조 후보 · AI) → 판별(진짜만) → 박스 → 검수 화면 → 단색 PNG
```

## 역할별로 읽을 것 — 자기 줄만 보면 된다

| 담당 | 읽을 것 | 작업 폴더 |
| --- | --- | --- |
| **프론트** | [frontend/README.md](frontend/README.md) — 실행, 여러 사진 검수, 내보내기 | `frontend/` (React + TypeScript + Vite) |
| **백엔드** | [docs/contracts.md](docs/contracts.md) — API 계약(1.4: `span_id`·`/meta`·로컬 전용 반영). 남은 일은 `rule_id`·`/feedback`(팀 결정 대기) | `pixelclean/server/`, `pixelclean/blocks/`, `pixelclean/schema.py` |
| **데이터** | [evalset/README.md](evalset/README.md) — 실제 화면 평가셋 만드는 법 · 템플릿은 `pixelclean/data/synth/templates.py` 끝에만 추가 | `evalset/`, `pixelclean/data/synth/` |
| **AI** | [docs/HANDOFF.md](docs/HANDOFF.md) — 수치·실험 기록·지뢰 (길다. AI 담당만) | `pixelclean/detect/`, `pixelclean/eval/`, `scripts/gpu_run.sh` |

전체 일정과 역할은 팀 계획 문서(Claude Docs 링크는 팀 채팅에). 서로 만나는 지점은 둘: 백엔드 ↔ 프론트 = `docs/contracts.md`, 백엔드 ↔ AI = `pixelclean/detect/pipeline.py::detect()`(텍스트 블록 → 스팬, 순수 함수).

## 실행 (GPU 불필요, 5분)

Python 3.10 이상이 필요하다 — `python --version`(macOS·Linux는 `python3 --version`)으로 먼저 확인한다.

Windows (PowerShell):

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[ocr,server,synth,dev]"
.venv\Scripts\python -m pytest -q                   # 전부 passed(몇 개 skipped)면 정상
.venv\Scripts\python -m pixelclean.server --open    # 첫 실행 때 OCR 모델 자동 다운로드. 화면이 빌드돼 있으면 브라우저가 열린다
```

macOS / Linux:

```bash
brew install libomp                                 # macOS만 — 판별기(LightGBM)가 쓴다. 없으면 libomp.dylib를 못 찾는다는 오류
python3 -m venv .venv                               # macOS 기본 python3는 3.9라 안 된다 — brew install python@3.12 뒤 python3.12 -m venv .venv
.venv/bin/python -m pip install -e ".[ocr,server,synth,dev]"
.venv/bin/python -m pytest -q
.venv/bin/python -m pixelclean.server --open
```

- `python -m pixelclean.server`는 이 컴퓨터(`127.0.0.1:8000`)에서만 받고 접속 기록(클라이언트 주소)을 남기지 않는다. 화면이 빌드돼 있지 않으면
  `--open`이어도 브라우저를 열지 않는다(API만 뜬다). 뜨면
  `http://127.0.0.1:8000/health` → `{"ok": true, ...}`. API는 [contracts.md](docs/contracts.md) 2절. 서버만 돌릴 때 필요한 것은 `.[ocr,server]`다.
- **시연 (백엔드 + 화면)**: 화면을 한 번 빌드하면 서버가 같은 주소에서 내준다 — `frontend` 폴더에서 `npm ci` 뒤 `npm run build`(Node 20.19
  이상의 20.x 또는 22.12 이상 — Vite 8 요구), 그다음 저장소 폴더에서 `python -m pixelclean.server --open`. 화면을 고치는 중이면 서버는 그대로
  두고 `frontend` 폴더에서 `npm run dev` → `http://localhost:5173`(개발 서버가 `/api`를 8000으로 넘긴다). 명령을 `&&`로 잇지 않은 것은
  Windows PowerShell 5.1에서 문법 오류이기 때문이다.
- uvicorn을 직접 띄울 때: `python -m uvicorn pixelclean.server.app:app --port 8000 --no-access-log --ws none`(빌드된 화면이 있으면 화면도
  내준다). `--ws none`은 이 앱에 없는 웹소켓을 끈다 — 핸드셰이크가 남기는 로그 줄은 앱이 거르지만, 쓰지 않는 프로토콜은 열어 두지 않는다.
  Windows·파이썬 3.12 이상에서는 이렇게 띄우면 끌 때 Ctrl+C를 두 번 눌러도 열린 연결(돌던 분석·줄 선 요청, 멈춘 업로드)이 끝나야 꺼진다
  (uvloop이 없다) — 평소에는 실행기로 띄운다(계약 2절).
- 예전에 만든 venv라면 위 설치 줄(`pip install -e ".[ocr,server,synth,dev]"`)을 한 번 더 돌린다 — 서버는 Starlette 1.1 이상이 필요하다(보안 수정).
  `-U`는 붙이지 않는다(OCR 패키지까지 올라가 결과가 바뀔 수 있다).
- 터미널 시연: `.venv\Scripts\python scripts\demo.py --noise` — 룰 / 룰+구조 후보 / 전체가 같은 텍스트에서 뭘 잡는지.
- 서버 없이 이미지 하나 가리기: `.venv\Scripts\python -m pixelclean.cli mask shot.png` → `shot.masked.png` (단색 박스, 새 캔버스. `scan`은 박스 목록 JSON).
- 탐지기 동결판은 `rules-v3.13.1`입니다. [v3.13 병합 결과](docs/MERGE_v3.13.md)와 [v3.13.1의 모델 로딩·검수 알림 변경점](docs/STATUS_2026-12-01_v3.13.1.html)을 참고하세요.
- 시연 이미지: `demo/*.png` (전부 가짜 값).

## 모두가 지킬 것

- **실제 키·비밀번호·개인정보를 코드·테스트·이미지·git에 넣지 않는다.** 가짜 값은 `python -c "from pixelclean.data.synth.fakes import Fakes; f=Fakes(); print(f.github_pat(), f.password())"`.
- 마스킹은 단색 박스만(블러·모자이크 금지). 내보내기는 새 캔버스에 재인코딩. 이미지·OCR 텍스트는 어디에도 저장하지 않는다.
- 평가용 데이터(실제 평가셋 등)는 학습에 쓰지 않는다 — 코드가 막는다(`pixelclean/data/loaders.check_role`).
- 커밋 전 `pytest -q` 통과. 클론한 뒤 한 번 `git config core.hooksPath scripts/githooks`를 실행하면 커밋할 때 자동으로 돈다(동결·커밋 금지 파일 검사 포함, [docs/HARNESS.md](docs/HARNESS.md)).

## 폴더

```
pixelclean/          파이썬 패키지 — ocr/ blocks/ server/(백엔드) · detect/ data/ eval/(AI) · schema.py taxonomy.yaml config/
frontend/            여러 사진 검수·편집·내보내기 화면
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
