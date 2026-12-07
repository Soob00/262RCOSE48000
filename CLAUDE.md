# 픽셀클린 (PixelClean) — Claude Code 작업 지침

스크린샷을 붙여넣으면 2초 안에 API 키·비밀번호·한국어 개인정보를 찾아 단색 박스로 가려 주는 서비스.
계획서 v2(개발자 모드, 2026-09-21 범위 축소 결정): https://claude.ai/code/artifact/f9674134-a8b4-44f2-8e67-666d11e319be
계획서 v1(원본): https://claude.ai/code/artifact/a274380a-3cb1-4bca-8578-272ee6fabaa0
**새 Claude 세션은 작업을 시작하기 전에 [docs/HANDOFF.md](docs/HANDOFF.md)를 먼저 읽을 것.** 현황·측정 수치·지뢰·미구현·우선순위·논문 읽기 순서가 전부 거기 있다. 이 파일(CLAUDE.md)은 규칙, HANDOFF.md는 현황이다. 규칙을 강제하는 장치(동결·봉인·1회 측정, git 훅, CI)는 [docs/HARNESS.md](docs/HARNESS.md). (팀원용 안내는 README의 역할별 표 — HANDOFF는 AI 담당 전용.)

## v2 범위 (v1과 다른 점 — 아래 본문보다 우선)

- **MVP(1~8주차, 8주차 동결) = 개발 시크릿 5종만**: api_key, token, password, connection_string, private_key (+ 오탐 억제용 placeholder, hash_or_id). 2026-09-21 결정.
- 확장 1단계(9~10주차): email, phone, rrn, card, account와 한국어 문맥. 확장 2단계(최선 노력): name, address, employee_id. 한국 식별자 룰은 이미 구현돼 있으니 지우지 말고 MVP에서는 설정으로 꺼 둔다.
- MVP의 OCR은 영문 인식 모델 단일. 한국어 인식을 더한 이중 인식은 확장 1단계.
- 주 KPI: MVP 5클래스·OCR이 읽은 텍스트 기준 미탐 ≤3%. 이미지 E2E는 ≤10% 목표로 병기. 평가·ablation은 항상 "MVP 대상"과 "확장 단계 클래스"를 나눠 집계한다.
- 평가셋 500장 = 개발 화면·시크릿 350장(MVP) + 개인정보·한국어 화면 150장(확장).
- 탐지의 주역은 구조 기반 후보 생성기(할당문·헤더·플래그·URL, 퍼지 매칭) + 문맥 분류기. 토큰분류는 채팅·비정형 화면 담당.
- 룰 베이스라인은 둘: 충실판(gitleaks+한국 식별자+엔트로피)과 강화판(+키워드 할당 룰). 강화 룰은 ablation의 충실판 행에 섞지 않는다.
- OCR은 검출 1회 + 한국어·영문 이중 인식, 비싼 연산(확대 재인식)은 후보 줄에만. 기본 배포는 로컬 실행.

## 학교 GPU 서버 (aikusrv01~04)

- GPU: **NVIDIA TITAN Xp 12GB** (Pascal, compute capability 6.1). CUDA 12.0 / driver 535 / Ubuntu 22.04, RAM 48~128GB, 디스크 1.7TB SSD.
- **Tensor Core가 없다 → fp16·bf16 혼합정밀도를 쓰지 않는다.** GP102는 fp16 연산이 fp32의 1/64 속도라 켜면 느려진다.
  `detect/model/train.py::use_fp16()`이 compute capability 7.0 미만이면 자동으로 끈다. 새 학습 스크립트도 같은 규칙을 따를 것.
- 12GB면 KoELECTRA-base(batch 16, 512토큰)·xlm-roberta-base(batch 8~16) 모두 fp32로 들어간다. OOM이면 batch를 줄이고
  gradient accumulation으로 보정하거나 `chars.MAX_CHARS`를 낮춘다.
- Qwen3-VL-4B 비교군은 fp16 가중치만 8GB라 12GB에서 빠듯하다 → 4bit 양자화로 돌리거나 생략(선택 항목).
- **GPU 2개를 신청했다. 12GB 두 개이지 24GB가 아니다** — 모델 하나를 키우는 용도가 아니라 ablation 학습을 둘씩 병렬로 돌리는 용도다.
  HF Trainer는 기본적으로 보이는 GPU를 전부 잡아 DDP로 돈다. 두 실험을 동시에 띄우려면 반드시 GPU를 지정할 것:
  `CUDA_VISIBLE_DEVICES=0 python -m pixelclean.detect.model.train --model ... --out models/a` /
  `CUDA_VISIBLE_DEVICES=1 ... --out models/b` (모델이 작아 DDP로 쪼개는 것은 이득이 적다).

## 핵심 원칙

- AI 문제의 정의: "OCR이 뽑은 노이즈 있는 한·영 혼용 텍스트에서 스팬을 찾는 토큰 분류 + 후보 진위 판별". 이미지 모델이 아니다.
- 판별 모듈은 OCR과 분리된 순수 함수다: `텍스트 블록 리스트 → 스팬 리스트` (`pixelclean/detect/pipeline.py::detect`). OCR 없이 단위 테스트할 수 있어야 한다.
- 미탐 최소화 우선. Stage 0과 Stage 1 중 하나만 잡아도 후보. 정밀도는 Stage 2와 검수 UI가 회복한다.
- 마스킹은 단색 박스만. 블러·모자이크 금지(복원 공격). 내보내기는 새 캔버스에 재인코딩.
- 무저장: 이미지와 OCR 텍스트를 디스크·로그에 남기지 않는다. 로그에는 유형·개수·지연만.
  - 예외는 평가 도구 하나: `eval.evalset --ocr-cache`는 **가짜 값만 든 평가셋**의 OCR 줄을 JSON으로 저장한다(비교 실험이 같은 OCR을 쓰게). git이 무시하는 `out/`이나 저장소 밖에만 쓰고(추적 경로면 실행을 거부한다), 실제 사용자 화면에는 쓰지 않는다. 서버·CLI `mask`에는 캐시가 없다.
    같은 도구의 `--out`(값별 TSV — 정답 글자와 그 자리의 OCR 글자, 미탐·오탐을 사람이 나눌 때)도 같은 규칙이다: 무시 경로에만, 추적 경로면 거부.
- 테스트·예제·합성 데이터의 시크릿과 개인정보는 전부 가짜 값만 쓴다(`pixelclean/data/synth/fakes.py`가 런타임 생성). 실제 키를 코드나 픽스처에 넣지 않는다.
- 평가용 데이터(KDPII, SPY, 평가셋 500장)는 학습에 절대 섞지 않는다 — `pixelclean/data/loaders.check_role`이 코드로 막는다.

## 명령

```
.venv/Scripts/python -m pytest -q                              # 단위 테스트 (OCR·GPU 불필요)
.venv/Scripts/python scripts/harness.py status                 # 하네스 상태: 동결·git 훅·이미 잰 봉인 세트 (docs/HARNESS.md)
.venv/Scripts/python scripts/harness.py redteam --set R1 --dir redteam/R1/real   # 봉인(레드팀) 세트 1회 평가 — 동결판으로만, 같은 구성은 한 번만
.venv/Scripts/python scripts/make_bench_rulebook.py --out evalset/bench_v2 --seed 31201   # 룰북 기준 잡음 벤치마크(개발용; 확인용은 bench_v2h·31202, 끝에 한 번만) → evalset으로 평가 → scripts/bench_report.py --dir … --dump … [--base …]
.venv/Scripts/python -m pixelclean.eval.ablation --n 300 --noise 0.03   # 텍스트 레벨 ablation 표
.venv/Scripts/python -m pixelclean.eval.e2e --n 50             # 렌더→OCR→탐지 E2E (Edge + RapidOCR 필요)
.venv/Scripts/python -m pixelclean.data.synth.build --n 5000 --out data/synth_v1.jsonl
PIXELCLEAN_MSR_WINDOWS=<창 폴더> .venv/Scripts/python -m pixelclean.detect.filter.train_v3 --msr-dir <창 폴더> --out models/stage2_lgbm.txt --num-leaves 31 --lr 0.1   # 기본 Stage 2 v3.1 (2026-10-27, docs/MODEL_CARD.md)
.venv/Scripts/python -m pixelclean.detect.filter.train_msr --with-synth 4000 --out models/stage2_v2.txt   # 이전 v2(36피처) 비교군
.venv/Scripts/python -m pixelclean.cli mask shot.png               # 서버 없이 이미지 하나 가리기 (scan = 박스 JSON)
.venv/Scripts/python -m pixelclean.detect.filter.train         # Stage 2 합성 전용 비교군 → models/stage2_synth_only.txt
.venv/Scripts/python -m pixelclean.eval.msr --split test       # MSR 2026 벤치마크 — PIXELCLEAN_MSR_DIR 필요(저장소 밖)
.venv/Scripts/python -m pixelclean.eval.evalset --dir evalset/v4dev --split all --dump out/v4dev.jsonl --ocr-cache out/v4dev_ko.json   # 실화면 평가: 미탐(구간)·OCR 기준 미탐·OCR 통계·지연
.venv/Scripts/python -m pixelclean.detect.model.train --train data/synth_v1.jsonl   # Stage 1 (GPU 권장)
.venv/Scripts/python -m pixelclean.server --open                # 로컬 실행기: 127.0.0.1:8000만, 접속 기록·웹소켓·프록시 머리말 끔, 빌드된 화면(frontend/dist)까지
.venv/Scripts/python -m uvicorn pixelclean.server.app:app --port 8000 --no-access-log --ws none   # uvicorn으로 직접 띄울 때(빌드된 화면이 있으면 화면도 내준다. Windows·파이썬 3.12 이상에서는 강제 종료도 열린 연결(돌던 분석 등)을 기다린다 — 실행기 권장)
# 프론트는 frontend/ 에 담당자가 새로 만든다(docs/FRONTEND_REQUEST.md). 개발 프록시 /api → :8000
```

환경변수: `PIXELCLEAN_OCR`(auto|paddle|rapid), `PIXELCLEAN_STAGE1_MODEL`(모델 디렉터리), `PIXELCLEAN_STAGE2_MODEL`,
`PIXELCLEAN_DET_LIMIT`(OCR 검출 입력 최대 변), `PIXELCLEAN_BROWSER_CHANNEL`(msedge|chrome|chromium), `PIXELCLEAN_CORS`,
`PIXELCLEAN_MSR_DIR`(MSR 2026 벤치마크 Data 폴더 — 실제 유출 값이 있어 저장소 밖에 두고 값은 출력하지 않는다),
`PIXELCLEAN_STAGE2_CROSS`(Stage 2 cross-encoder 디렉터리 — 켜면 진위 판별을 LightGBM 대신 이 모델이 한다. MSR test F1 0.914).
`PIXELCLEAN_MSR_WINDOWS`(MSR 창 파일 폴더 — `python -m pixelclean.data.msr_windows`로 원본 CSV에서 생성. 저장소 밖, 값 출력 금지),
`PIXELCLEAN_SCOPE`(mvp(기본) = 개발 시크릿만 낸다 | all = 개인정보 박스도. 합성 평가(ablation·e2e)는 코드에서 all을 쓴다),
`PIXELCLEAN_OCR_THREADS`(OCR 추론 스레드, 기본 4 — 노트북 하이브리드 CPU에서 모든 코어보다 약 20% 빠름. 0 이하면 엔진 기본값),
`PIXELCLEAN_ALLOW_NO_STAGE2`(1이면 판별기 모델 없이도 서버를 띄운다 — 기본은 모델이 없으면 기동 실패, 2026-12-01),
`PIXELCLEAN_TIMEOUT_S`(서버의 요청 한 건 분석 제한, 기본 30초 — 분석을 작업 프로세스에서 돌리고 넘기면 죽인 뒤 504. 0 이하면 제한 없이 서버 프로세스 안에서, `server/worker.py`),
`PIXELCLEAN_WEB_DIR`(서버가 `/`에서 내줄 빌드된 화면 폴더, 기본 `frontend/dist`), `PIXELCLEAN_ALLOWED_HOSTS`(이 컴퓨터 밖 주소로도 받을 때 Host 목록, 이름이나 IP만 포트 없이 —
서버는 기본으로 이 컴퓨터에서 온 연결·루프백 Host·이 컴퓨터의 페이지 Origin만 받고 나머지와 프록시 머리말(X-Forwarded-For 등)이 붙은 요청은
403, `server/guards.py`. 이 값을 정하면 다른 기기의 연결도 받는다(인증 없음). 다른 출처는 `PIXELCLEAN_CORS`에 하나씩(`*`는 아무 출처도 열지 않는다), 둘 다 쉼표 구분).

**탐지 코드를 고칠 때**: [docs/RULEBOOK_TRACE.md](docs/RULEBOOK_TRACE.md)에서 그 수정이 지키게 할 룰북 행을 먼저 찾는다. 행이 없으면 코드가 아니라
룰북 안건이다. `tests/test_rulebook.py`(룰북 대조)가 깨지면 룰북을 어긴 것이다. 무엇을 고칠지는 평가의 "미탐 단계"와 잡음 벤치마크로 정한다.
지금 판은 rules-v3.13.1이다(동결 태그 `freeze/rules-v3.13.1`) — rules-v3.12에 김용재의 rules-v3.9(OCR 잡음 뷰 `detect/canon.py`, PEM 영역 박스, PIN 등)를 합친
rules-v3.13([docs/MERGE_v3.13.md](docs/MERGE_v3.13.md))에 판별기 모델 경로 수정과 확인 알림(`pixelclean/review.py`)을 더한 판이다. 가림 결과는 v3.13과 같다(MODEL_CARD §3-10).
새 OCR 잡음 대응은 규칙 정규식이 아니라 `detect/canon.py`에 넣는다. 방식은 [docs/PLAN_v3.12.md](docs/PLAN_v3.12.md)를 따른다: 풀 문제와 통과 기준을 먼저 적어 커밋하고, 문제마다 따로 넣고 따로 재고,
기준을 못 넘으면 빼고, 확인용 세트는 끝에 한 번만 잰다. 결과를 보고 규칙을 덧붙이는 식으로 하지 않는다([docs/REPORT_v3.12.md](docs/REPORT_v3.12.md)).

## 구조 (저장소 루트 = 이 폴더, Python 패키지 = `pixelclean/`, 프론트 = `frontend/`(담당자 신규 작성, 비어 있음), 평가셋 = `evalset/`(git 제외), 테스트 = `tests/`)

- `schema.py` — 15클래스, `Block/Span/DetectResponse`. 블록 안 라인 경계는 `"\n"`이고 Stage 1 토크나이저에서만 `[NL]`이 된다.
- `ocr/` — `engine.py`(인터페이스·전처리 결합), `rapid.py`(검증됨), `paddle.py`(미검증 — 설치 후 확인), `preprocess.py`
- `blocks/` — `merge.py`(조각 연결 → 블록 병합), `backmap.py`(스팬 → 라인별 박스)
- `detect/rules/` — gitleaks 로더(`re.ASCII` 필수), 한국 식별자, 엔트로피, PEM·접속 문자열, `structural.py`(구조 기반 후보 생성기 = 강화판, mode `rules+struct`·`full`)
- `detect/model/` — Stage 1 학습·추론, `detect/filter/` — Stage 2 피처·LightGBM
- `data/` — `label_map.yaml`, `to_char_bio.py`, `loaders/`, `augment.py`, `synth/`
- `eval/` — `metrics.py`, `ablation.py`(텍스트), `e2e.py`(이미지)
- `server/app.py` — `/detect`, `/meta`, `/eval/batch`, `/health`(`/api/x`로도). `decode.py`(업로드 → RGB: 형식·EXIF 방향·투명),
  `span_ids.py`(박스 id·span_id), `guards.py`(로컬 전용·본문 상한), `worker.py`(시간 제한 작업 프로세스), `__main__.py`(로컬 실행기)

## 탐지 결과 스키마

```json
{
  "boxes": [{"type": "api_key", "confidence": 0.97, "box": [x, y, w, h], "source": "rule|model|both", "masked_by_default": true}],
  "latency_ms": {"ocr": 0, "detect": 0, "total": 0},
  "image_size": [w, h]
}
```

좌표는 브라우저가 디코드한 그림(EXIF 방향 적용)의 픽셀 기준(계약 2절 좌표계). 줄바꿈으로 나뉜 스팬은 라인별 박스 여러 개로 낸다.

## KPI

미탐률 ≤3%, 오탐률 ≤10%, E2E ≤2초, 룰 대비 재현율 +15%p. 스팬은 문자 오프셋 80% 이상 겹치면 정답.
합성 인도메인 수치(ablation.py, e2e.py)는 회귀 확인용이지 KPI가 아니다.

## 라이선스 주의

쓰지 말 것: Piiranha(NC-ND), EXAONE(NC), OmniParser 검출기(AGPL), macshot 코드 직접 포함(GPLv3). 추천 스택은 전부 Apache/MIT.
`detect/rules/gitleaks.toml`은 gitleaks(MIT) 기본 설정 사본이다.
