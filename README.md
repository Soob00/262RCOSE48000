# 픽셀클린 (PixelClean)

스크린샷 속 API 키·비밀번호·한국어 개인정보를 찾아 복원 불가능한 단색 박스로 가린다.

**이 저장소를 처음 본다면 [docs/HANDOFF.md](docs/HANDOFF.md)부터 읽을 것.**

## 폴더 구조와 담당

| 경로 | 담당 | 내용 |
| --- | --- | --- |
| `pixelclean/detect/`, `pixelclean/data/`, `pixelclean/eval/`, `scripts/gpu_run.sh` | AI | 탐지 파이프라인(룰·구조 후보·판별기·문맥 모델), 합성 데이터, 평가 |
| `pixelclean/server/`, `pixelclean/blocks/`, `pixelclean/ocr/`, `pixelclean/schema.py` | 백엔드 | FastAPI(`/detect`, `/meta`, `/health`), OCR 연결, 스팬 → 박스, 응답 스키마. 계약은 `docs/contracts.md` |
| `frontend/` | 프론트 | 검수 UI. 비어 있음 — `docs/FRONTEND_REQUEST.md` 명세로 새로 만든다 |
| `evalset/` | 데이터 | 실제 화면 평가셋(png + json). 내용은 git 제외, README만 |
| `pixelclean/data/synth/templates.py` (+ `templates_team.py`) | 데이터 | 합성 화면 템플릿. 원본 리스트는 건드리지 말고 끝에만 추가 |
| `docs/` | 전원 | HANDOFF(현황), contracts(계약), FRONTEND_REQUEST(프론트 요청), RELATED_WORK(논문) |
| `models/stage2_lgbm.txt` | AI | 기본 판별기. 다른 모델 파일은 git 제외 |
| `demo/` | 전원 | 시연용 합성 스크린샷(가짜 값) |
| `tests/` | 각자 | 자기 영역 테스트. `pytest -q`가 항상 통과해야 한다 |

서로 겹치는 지점: 백엔드 ↔ 프론트는 `docs/contracts.md`, 백엔드 ↔ AI는 `pixelclean/detect/pipeline.py::detect()`(순수 함수: 텍스트 블록 → 스팬).
프론트 담당은 [docs/FRONTEND_REQUEST.md](docs/FRONTEND_REQUEST.md)(요청 순서·API 응답·라벨 JSON 형식), 전체 일정은 팀 계획 문서를 볼 것.

```
스크린샷 → 전처리 → OCR → 라인→블록 병합 → Stage 0 룰 ∪ Stage 1 AI → Stage 2 오탐 필터 → 픽셀 박스 → 검수 UI → PNG 재인코딩
```

## 빠른 시작 (Windows, GPU 불필요)

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[ocr,server,synth,dev]"
.venv\Scripts\python -m pytest -q
.venv\Scripts\python -m uvicorn pixelclean.server.app:app --port 8000   # 첫 실행 때 OCR 모델(ONNX) 자동 다운로드
# 프론트는 frontend/ 에 담당자가 docs/FRONTEND_REQUEST.md 명세로 새로 만든다. 서버만 띄우면 /detect·/health가 동작
```

Stage 1 가중치가 없으면 서버는 룰(+엔트로피+Stage 2)만으로 동작한다. 학습 후 `PIXELCLEAN_STAGE1_MODEL=models/stage1`로 켠다.

## 판별 모듈만 쓰기 (OCR 불필요)

```python
from pixelclean.detect.pipeline import detect
spans = detect(["DB_PASS=...\n담당자 010-0000-0000"], mode="rules+entropy")  # mode가 ablation 플래그
```

## 데이터·학습·평가

| 작업 | 명령 |
| --- | --- |
| 합성 학습셋 (렌더 → 열화 → OCR → 라벨 정렬) | `python -m pixelclean.data.synth.build --n 5000 --out data/synth_v1.jsonl` |
| Stage 2 LightGBM | `python -m pixelclean.detect.filter.train` |
| Stage 1 KoELECTRA (GPU) | `pip install -e ".[train]"` 후 `python -m pixelclean.detect.model.train --train data/synth_v1.jsonl` |
| 텍스트 레벨 ablation 표 | `python -m pixelclean.eval.ablation --n 300 --noise 0.03 [--stage1 models/stage1]` |
| 이미지 E2E (픽셀 누출·IoU·지연) | `python -m pixelclean.eval.e2e --n 50` |

합성 렌더는 설치된 Edge를 쓴다(`PIXELCLEAN_BROWSER_CHANNEL=chrome|chromium`으로 변경).
합성 인도메인 수치는 회귀 확인용이다. KPI는 독립 평가셋 500장에서만 낸다.

## 원칙

단색 박스만(블러·모자이크 없음) · 새 캔버스 재인코딩 · 이미지/OCR 텍스트 무저장 · 테스트 값은 전부 가짜 ·
평가 데이터(KDPII, SPY, 평가셋)는 학습 금지(`data/loaders.check_role`).

`pixelclean/detect/rules/gitleaks.toml`은 [gitleaks](https://github.com/gitleaks/gitleaks)(MIT) 기본 설정 사본이다.
