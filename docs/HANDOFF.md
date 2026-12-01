# 픽셀클린 인수인계 문서

작성: 2026-10-11 (논문 조사·홀드아웃 수치 반영) · 대상: **AI 담당(과 다음 AI 담당)**. 길다 — 프론트·백엔드·데이터는 README의 역할별 문서만 보면 된다.
같이 볼 것: [CLAUDE.md](../CLAUDE.md)(작업 지침·범위), [docs/contracts.md](contracts.md)(파트 간 계약),
[docs/RELATED_WORK.md](RELATED_WORK.md)(선행 연구), [README.md](../README.md)(실행법)

---

## 1. 3분 요약

개발자가 공유하는 스크린샷에서 API 키·토큰·비밀번호·접속 문자열·개인 키를 찾아 **복원 불가능한 단색 박스로 가리는 로컬 실행 도구**다.

핵심 주장은 하나다. **스크린샷에서는 OCR이 글자를 틀리기 때문에 정규식 기반 탐지가 구조적으로 무너진다.** 실측으로 시크릿의 35~45%가 OCR을 거치며 한 글자 이상 틀렸다. 그래서 값의 *자리*(할당문·헤더·플래그)로 후보를 뽑고 *문맥*으로 진위를 판별한다. 글자가 몇 개 틀려도 동작하는 구조다.

**지금 상태:** 룰 기반 전체 경로가 동작한다. 붙여넣기 → 탐지 → 검수 → 단색 PNG 내보내기까지 실제 브라우저에서 확인했다. 파이썬 테스트 51개 통과. 문맥 모델은 CPU 스모크 학습까지만 했고 본학습은 GPU 서버에서 해야 한다.

**가장 큰 빈 곳:** 실제 스크린샷으로 평가한 적이 한 번도 없다. 모든 수치가 합성 데이터다.

> **2026-11-30 — rules-v3.12 (이 브랜치 `ai/detector-v3.12`, 탐지 커밋 `4c30b59`, 태그 `freeze/rules-v3.12`) — 지금 판.** v3.9~v3.11.1은 결과를 보며
> 규칙을 쌓은 실험판이라 합치지 않고, 기준선 v3.8.3에서 **계획을 먼저 쓰고**([PLAN_v3.12.md](PLAN_v3.12.md)) 문제별로 다시 만들었다: P1 OCR 구분자 잡음,
> P2 줄바꿈 꼬리, P3 룰북 문장 셋, P4 약한 값 × 자리, 그리고 후보 여덟 중 하나(영문 표 머리글)만. 문제마다 커밋 하나, 넣을 때마다 측정.
> 확인용 벤치마크(끝에 1회): OCR이 읽은 값의 미탐 26.2% → 2.7%(목표 3% 달성), 가리면 안 되는 값을 가림 20.8% → 9.7%(목표 5% **미달** — 공유 링크).
> 레드팀 사후 수치: 실사용 미탐 49 → 22, 공격 16 → 15. **독립 수치는 여전히 v3.8.2의 5.6%.** 결과·한계·남은 문제는 [REPORT_v3.12.md](REPORT_v3.12.md).
> 탐지 코드를 고칠 때는 PLAN의 방식(문제·기준 먼저, 따로 넣고 따로 재기)을 따른다.
>
> **2026-11-30 — rules-v3.11.1 (실험판, 브랜치 `ai/detector-v3.11`, 커밋 `dd1c65a`, 태그 `freeze/rules-v3.11.1`).** 고치는 방식을 바꿨다: 룰북이 잣대다.
> (1) 룰북 대조 테스트 83개(`tests/test_rulebook.py`)와 룰북 ↔ 규칙 ↔ 테스트 대응표([RULEBOOK_TRACE.md](RULEBOOK_TRACE.md)) — 코드 수정은 대응표의
> 행을 먼저 찾는다. (2) 평가가 미탐을 단계별로(OCR·후보·판별기·정책·줄바꿈), 오탐을 규칙별로 낸다. (3) 룰북 기준 잡음 벤치마크
> (`scripts/make_bench_rulebook.py`) — 룰북 사례를 글자 크기·화면별로 렌더해 OCR에 통과시킨다. 벤치마크가 룰북 문장 세 개가 깨져 있던 것
> (키 이름 뒤 hex, 대화 줄의 호스트명, 시각이 붙은 답 말풍선)을 찾아 고쳤다: 벤치마크 미탐 9.4% → 2.8%(개발용 시드), 10.2% → 4.5%(다른 시드).
> **레드팀 세트는 그대로다**(실사용 18, 공격 15). 공격 세트 미탐의 절반은 판별기다. 작은 글씨 OCR은 확대·영문 모델 모두 효과 없음.
> [MODEL_CARD.md](MODEL_CARD.md) §3-8.
>
> **2026-11-30 — rules-v3.10 (브랜치 `ai/detector-v3.10`, 커밋 `523fb84`, 태그 `freeze/rules-v3.10`).** 분석 담당 세션이 실사용 미탐 48건을
> 유형 15개로 정리해 줬다(값 없이 구조와 지어낸 재현 예시만 — 모델 담당은 세트를 보지 않았다). 규칙으로 고칠 수 있는 12개 유형을 고쳤다:
> 접속 문자열 구분자 옆 OCR 공백(최대 유형), 타입 주석 할당, 키+값 붙음, `=`→`-` 오독, 키만 있는 줄 아래의 값, 개인 키 꼬리·머리줄 등.
> 실사용 미탐 48 → 18(3.4%), OCR 무오류 기준 15 → 0 — **단, 그 세트를 보고 고친 사후 수치라 KPI 근거가 아니다.** 개발에 쓰지 않은 공격 세트는
> 16 → 15로 거의 그대로. dev·시크릿 없는 코퍼스·KDPII는 v3.9.1과 결과 동일(오탐 회귀 없음). 남은 18건 중 15건은 작은 채팅 캡처의 OCR 붕괴.
> 다음: 새 시험 세트로 1회 측정, 작은 캡처 OCR. [MODEL_CARD.md](MODEL_CARD.md) §3-7.
>
> **2026-11-30 — rules-v3.9.1 (실험판, 브랜치 `ai/detector-v3.9`, 태그 `freeze/rules-v3.9.1`).** 레드팀 세트를 열지 않고, 집계에서 추정한 약점을
> 직접 만든 화면(`scripts/make_devset_v39.py`)으로 고쳤다. 직접 만든 화면에서는 미탐 27.9% → 10.0%, **레드팀 실사용 세트에서는 변화 없음**
> (R1 12 → 12, R2 37 → 36, 오탐 박스 +2 — 사후 수치). 추정한 유형이 실제 미탐과 맞지 않았다. 배포 판이 아니다. [MODEL_CARD.md](MODEL_CARD.md) §3-6.
> 다음: 미탐 49건의 유형을 라벨러에게 말로 받기(세트는 봉인 유지).
>
> **2026-11-30 — rules-v3.8.3 (배포 후보, 커밋 `7a5f19b`, 태그 `freeze/rules-v3.8.3`).** v3.8.2는 `/`로 시작하는 긴 비밀번호 값
> (`DB_PASSWORD=/AbC…+x`)에서 탐지가 끝나지 않는다 — 경로 정규식의 겹친 반복. **v3.8.2를 배포하지 말 것.** v3.8.3은 같은 문자열을 받는
> 선형 시간 정규식으로 바꾼 것이고 탐지 결과는 v3.8.2와 같다(레드팀 수치 그대로). GitHub의 v3.8.1에는 없는 버그. [MODEL_CARD.md](MODEL_CARD.md) §3-5.
>
> **2026-11-30 — 레드팀 평가(1회).** 동결판 v3.8.2, 실사용 340장·정답 523개: 주 KPI(OCR 무오류 기준 미탐) **5.6% — 목표 3% 미달**, 이미지 기준 9.4%
> (R1 4.7% · R2 13.7%), 오탐 박스 2.4%. 약점: 제대로 읽은 비밀번호(R1), 줄바꿈된 접속 문자열·개인 키·API 키와 OCR 오독(R2). 이 340장은 다시 재지 않는다.
> [REPORT_2026-11-30.md](REPORT_2026-11-30.md) · [MODEL_CARD.md](MODEL_CARD.md) §3-4.
>
> **2026-11-30 — 하네스.** 동결·봉인·1회 측정을 스크립트와 훅으로 강제한다: `scripts/harness.py`(status·check-freeze·redteam), git pre-commit
> (`git config core.hooksPath scripts/githooks`), Claude Code 훅(`.claude/settings.json`), CI. [HARNESS.md](HARNESS.md).
>
> **2026-11-14 — rules-v3.8.2 (레드팀 평가 동결판, 커밋 `bc99f0a`).** 레드팀 세트를 열기 전 코드 리뷰로 탐지 결함 5건을 고쳤다:
> 공유 링크 속 공급자 토큰, 줄바꿈 꼬리(범위 mvp·민감도), D3가 작업 폴더 경로·키워드 없는 대화 후보까지 가리던 것. dev 253장·시크릿 없는
> 코퍼스·KDPII 대화 모두 v3.8.1과 결과 동일. 평가 실행기는 주 KPI(OCR 기준 미탐)·신뢰구간·OCR 통계를 낸다. [MODEL_CARD.md](MODEL_CARD.md) §3-3.
> 레드팀 세트: R1(Hansung Kim, 실사용 170 + 공격 30)·R2(채민, 170 + 30, AI 보조 라벨 — 사람 교차 라벨 20장 대기). 실사용은 동결판으로 1회만 잰다.
>
> **2026-11-06 — rules-v3.8.1 (룰북 v3.8.1 + D1~D4 반영).** 접속 문자열 범위·약한 비밀번호 예시값 판정·비밀번호 자리 회색 판정·문서 공유 링크,
> 개인정보 범위 스위치(`PIXELCLEAN_SCOPE`, 기본 mvp = 개발 시크릿만), 응답 `reason` 필드(schema 1.2). 레드팀 실사용 세트를 받기 전에 동결한다.
> 결정: [DECISIONS_2026-11-04.md](DECISIONS_2026-11-04.md) · 규칙·수치: [MODEL_CARD.md](MODEL_CARD.md) §3-2 · 정책 테스트 `tests/test_policy.py`.
>
> **2026-10-28 밤 갱신 — v3.7.** 한글 대화 줄의 단서 없는 비밀번호 규칙(`ctx-chat`)을 더했다. 처음 보는 카톡형 대화(v3chat) 미탐 31/38 → 4/38, 기존 평가셋 미탐 변화 없음.
> 10-22 버전(`a0f338b`)과 같은 OCR 캐시로 전체 재비교: 810장·정답 1,716개 미탐 551 → 49, 잘못 가린 박스 511 → 142. 약점: 사람이 쓴 오픈소스 코드·문서(v3auto) 9/37 그대로.
> 요약은 [REPORT_2026-10-28.md](REPORT_2026-10-28.md), 규칙은 [MODEL_CARD.md](MODEL_CARD.md) §3-1, 자세한 건 §4 맨 앞 절. 테스트 292 passed / 3 skipped.
>
> **2026-10-28 갱신 — v3.6.** 주 KPI(OCR이 읽은 텍스트 기준 미탐)를 평가기에 추가했고, 줄바꿈 이어 다시 보기·표·OCR 관용·판별 뒤 보정을 더했다.
> 동결 뒤 새로 만든 브라우저 화면 84장(v2c)에서 미탐 3.0%, OCR 기준 0/107, 오탐 박스 7.4%. 터미널·IDE까지 섞인 마지막 독립 평가(v3.4, v2 test 새 85장)는
> 미탐 5.9%, OCR 기준 4.7%. 테스트 286개. 전 과정 설명 페이지 `../data/PixelClean_비식별화과정_v3.6_2026-10-28/index.html`. 자세한 건 §4 맨 앞 절.
>
> **2026-10-27 갱신 (최신 현황은 §4 맨 앞 "2026-10-27" 절과 [MODEL_CARD.md](MODEL_CARD.md)).** 실화면 평가셋 v1(144장)·v2(380장)가 생겼고,
> 10-25·26 규칙(레이아웃·비밀번호 자리·이웃 문맥) 위에 OCR 강건성·정밀도 수정과 **Stage 2 v3.1 판별기(83피처)**를 더했다.
> 잠금 test(v1) 미탐 28.6% → 5.7%, 처음 보는 v2 test 55장 35.3% → 12.5%, 시크릿 없는 코드·문서 텍스트 오탐 스팬 −96%. 테스트 230개.

---

## 2. 30분 안에 돌려 보기

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[ocr,server,synth,dev]"

.venv/Scripts/python -m pytest -q                 # 51 passed 나오면 정상 (OCR·GPU 불필요)
.venv/Scripts/python -m pixelclean.eval.ablation --n 300 --noise 0.03   # 텍스트 레벨 표 (기본 --split holdout = 보고용)
.venv/Scripts/python -m pixelclean.eval.ablation --n 300 --noise 0.03 --split train   # 학습 템플릿 — 암기 정도 비교용
PIXELCLEAN_MSR_DIR=<저장소 밖 MSR Data 폴더> .venv/Scripts/python -m pixelclean.eval.msr --split test   # 실제 텍스트 Stage 2 정밀도
.venv/Scripts/python -m uvicorn pixelclean.server.app:app --port 8000   # 첫 실행 때 OCR 모델 자동 다운로드
# 프론트는 frontend/ 에 담당자가 새로 만든다(docs/FRONTEND_REQUEST.md, 2026-10-22부터)
.venv/Scripts/python scripts/demo.py --noise        # 터미널 시연: 룰 / 룰+구조 / 전체 비교 (OCR·서버 불필요)
```

브라우저에서 스크린샷을 붙여넣으면 박스가 뜬다. 이게 되면 환경 구성이 끝난 것이다.

OCR 없이 판별기만 쓰려면:

```python
from pixelclean.detect.pipeline import detect
spans = detect(["DB_PASS=...\n담당자 010-0000-0000"], mode="rules+entropy")
```

---

## 3. 코드 지도

파이썬 약 2,570줄 + 테스트 약 500줄. 프론트엔드는 2026-10-22에 저장소에서 뺐다(담당자가 새로 만든다, 이전 버전은 `../pixelclean_web_backup_20261022`). 모듈별 담당은 아래와 같다.

| 경로 | 역할 | 상태 |
| --- | --- | --- |
| `pixelclean/schema.py` | 15클래스 정의, `Block`/`Span`/`DetectResponse`. 택소노미는 `taxonomy.yaml`에서만 읽는다 | 완료 |
| `pixelclean/ocr/engine.py` | OCR 엔진 인터페이스 + 전처리 결합 | 완료 |
| `pixelclean/ocr/rapid.py` | RapidOCR(ONNX) 어댑터. 문자 단위 좌표까지 뽑는다 | **검증됨** |
| `pixelclean/ocr/paddle.py` | PaddleOCR 어댑터 | **미검증** — 설치 후 확인 필요 |
| `pixelclean/ocr/preprocess.py` | 어두운 화면 반전, 작은 글자만 2배 확대 | 완료 |
| `pixelclean/blocks/merge.py` | 같은 행 조각 연결 → 블록 병합 | 완료 |
| `pixelclean/blocks/backmap.py` | 스팬 → 라인별 픽셀 박스 | 완료 |
| `pixelclean/detect/rules/` | gitleaks 222규칙, 한국 식별자, 엔트로피, PEM·접속 문자열 | 완료 |
| `pixelclean/detect/filter/` | 오탐 필터(LightGBM 3-class). `train_msr.py --with-synth`가 기본 모델, `train.py`는 합성 전용 비교군 | 기본 모델 = MSR+합성 (2026-10-11) |
| `pixelclean/detect/model/` | 토큰 분류 학습·추론 | CPU 예비 학습만. GPU 본학습 대기 |
| `pixelclean/data/loaders/msr.py`, `pixelclean/eval/msr.py` | MSR 2026 벤치마크 로더·평가 (후보 단위, 값 미출력) | 완료 |
| `pixelclean/detect/pipeline.py` | **진입점.** `detect(blocks, mode, preset, stage1)` | 완료 |
| `pixelclean/detect/canon.py` | OCR 구분자 잡음을 되돌린 뷰(원문 위치 대응표 포함). `detect`가 원문과 뷰 둘 다에서 후보를 뽑아 합친다 — 새 OCR 관용은 규칙이 아니라 여기에 | rules-v3.9 (2026-11-30) |
| `pixelclean/data/synth/` | 템플릿 → HTML 렌더 → 열화 → OCR → 라벨 정렬 | 완료 |
| `pixelclean/eval/` | 지표, 텍스트 ablation, 이미지 E2E | 완료 |
| `pixelclean/server/app.py` | `/detect`, `/eval/batch`, `/health` | 계약 v1.1 미반영 |
| (프론트) | 검수 UI — 저장소 밖, 담당자 신규 작성. 명세 `docs/FRONTEND_REQUEST.md` | 0에서 시작 |

**설계 원칙 하나만 기억하면 된다:** `detect()`는 OCR과 분리된 순수 함수다. 텍스트 블록을 받아 스팬을 돌려준다. 이미지도 파일도 건드리지 않는다. 덕분에 OCR 없이 단위 테스트가 된다. 이 경계를 깨지 말 것.

---

## 4. 측정된 수치

### 2026-12-01 — rules-v3.13: v3.12와 v3.9를 합친 판 (지금 판)

탐지 코드가 v3.8.1에서 둘로 갈라져 있었다(조수빈 v3.12 — 룰북·잡음 벤치마크 기준 / 김용재 v3.9 — 아래 항목, 레드팀 화면 기준). 합친 기록과 수치는
[MERGE_v3.13.md](MERGE_v3.13.md). 양쪽 테스트 594개 통과, 레드팀 실사용 미탐 16/523·오탐 박스 8/1,024·공격 2/58(전부 사후 수치),
확인용 벤치마크는 v3.12와 같다(OCR이 읽은 값의 미탐 2.7%, 가리면 안 되는 값을 가림 9.7%). 남은 실사용 미탐 16건은 전부 OCR 오독 쪽이다.
v3.9에서 들어온 PIN 규칙은 2026-12-01에 룰북 행 D5가 됐다([DECISIONS_2026-12-01.md](DECISIONS_2026-12-01.md), 룰북 대조 테스트 90개). 일부만 가려 적은 키는 정하지 않았다(같은 문서).
같은 날 서버에 분석 시간 제한(`PIXELCLEAN_TIMEOUT_S`, 기본 30초 — 넘기면 작업 프로세스를 죽이고 504, `server/worker.py`)과 평가 도구의 값별 TSV(`--out`)를 넣었다.

### 2026-11-30 — rules-v3.9: 레드팀 미탐 일반화 수정 (판별기 가중치는 그대로 b25db20a)

레드팀 1회 평가(11-24, 동결판 ce6a621 — **보고 수치는 그대로**: 실사용 미탐 9.6% 50/523, 오탐 2.2%)의 미탐을 사례별 정규식 덧대기 대신
공통 원인 단위로 고쳤다. **이 결과를 보고 고쳤으므로 레드팀 R1·R2는 이제 개발용이다 — 미탐 ≤3% 확인은 새 평가셋으로.**

- OCR 구분자 잡음 뷰(`detect/canon.py`): URL 안 공백, 키 이름 `_`→공백, 키 뒤 `=`→`-`, 구분자 누락, 공백이 올 수 없는 자리(URL 사용자 정보·.env 값)의 공백,
  `//` 누락을 원문 위치 대응표와 함께 되돌리고 `detect`가 원문+뷰 합집합(엔트로피는 원문만, 원문의 정확한 스팬 안이면 뷰 후보는 버림).
- D3 일반화(`filter._keyed_slot`): 키 이름 자리(struct-*·layout-*)의 적어 둔 값(16자 이상·숫자 포함, 코드 식 아님)은 판별기가 해시로 봐도 가림+확인 필요.
  키 이름에 sha·hash·digest·commit·etag·uuid·id 등이 있으면 판별기를 따른다(REDTEAM_GUIDE 4절).
- PEM: 표식 OCR 관용(점·`PRVATE`·끝 대시 생략)은 정의 한 곳에서, 머리줄·꼬리줄은 줄 단위로 빼고, 접힌 짧은 꼬리 줄은 본문, 블록 상한 8→64,
  줄바꿈 잇기에서 PEM 제외, 박스는 영역(`backmap._pem_fill` — OCR이 못 읽은 한 글자 꼬리 줄까지).
- 타입 주석 할당 `name: str = "값"`, D2 `DB_PASSWORD=password`(환경변수 키는 변수 참조가 아니다)와 YAML `password: password`
  (줄 맨 앞 설정 형식은 가림, 괄호·중괄호 안·끝 쉼표인 코드의 변수 전달은 회색 — 사용자 결정 2026-11-30).
- PIN 형식 규칙(`rules._PIN`, 사용자 결정 2026-11-30): 'pin' 바로 뒤 숫자 4~8자리 또는 묶음 — Werkzeug `Debugger PIN: 123-456-789`,
  HSM `--pin`·`--so-pin`·`pin-value=`, 배포 승인 PIN. GPIO 핀 번호(1~2자리)·`pinMode`·버전 고정은 아니다.
- 일부 가려진 키(`sk_live_****…`)는 키 이름 자리 원칙으로 가린다 (사용자 확인 2026-11-30 "확실히 가리는 편이 낫다").

| 같은 OCR 캐시 | 동결판 ce6a621 | rules-v3.9 |
| --- | --- | --- |
| 레드팀 실사용 미탐 (개발용) | 50/523 (9.6%) | 17/523 (3.3%) |
| 레드팀 실사용 오탐 박스 | 22/986 (2.2%) | 7/1018 (0.7%) |
| 레드팀 공격 미탐 | 16/58 | 2/58 |
| 기존 평가셋 v1~v3chat 미탐 / 오탐 (회귀) | 45/1716 · 102/2256 | 43/1716 · 102/2254 (새 미탐·오탐 0) |
| 시크릿 없는 코드 3,000파일 가림 스팬 (`nosecret_fp.py`) | 374 | 376 (+2 = `Signature: <16진수>` 한 줄) |
| 탐지 지연 p50 / p95 (1,210장) | 3.4 / 8.2ms | 4.5 / 10.7ms |

- 12-01 추가: 키워드 OCR 혼동 글자를 복합어 뒷부분까지(`REDIS_PASSW0RD`), 구분자와 따옴표 사이 끼인 글자(`"X-Api-Key":P"…"`, 뷰 7번).
- 주 KPI 기준(OCR이 값을 정확히 읽은 정답만, evaluate.py miss_rate_read): 레드팀 실사용 동결판 12/252(4.8%) → v3.9 0/252(95% CI 상한 1.5%, 개발용). 거의 읽은 값(CER≤0.1)은 28/434 → 2/434.
- 남은 실사용 미탐 17: 열화 화면(폭 381~537px) OCR 오독 15(PEM 부분 3 포함 — 사람 눈으로는 대부분 읽힘, 노출 위험 있음),
  말풍선 시각·한 글자 꼬리 2(비밀번호는 가려짐, 허용).
  공격 2: `API key is rejected: sk_****…`(키워드와 값 사이에 문장), 줄바꿈 URL 꼬리.
- 열화 화면 OCR 실험(12-01, 탐지는 v3.9 고정): 열화 9장 미탐 현재 13 → PP-OCRv6 small 6(장당 +10~20%), v5 server·v6 medium은 장당 2~5초(E2E 초과),
  2배 확대는 효과 없음. 그러나 **v6 small로 통째 교체하면 기존 평가셋 미탐 43 → 289**(v3chat 3 → 31/38): v6는 한국어를 지원하지 않아
  `DB 비밀번호 <값>` 같은 한국어 라벨 근거가 사라진다. 레드팀 실사용도 18 → 14(고침 11·새로 9, O→0 키워드 혼동 포함)로 맞바꿈.
  → 교체하지 않는다. 쓰려면 한국어 v5 + v6 보조 인식(후보 줄만)으로 — CLAUDE.md의 "이중 인식, 비싼 연산은 후보 줄에만" 계획과 같다.

### 2026-10-28 밤 — v3.7 + 10-22 기준 전체 재비교 (최신, 작업기록 `../data/작업기록_2026-10-28_v3.7.md`)

같은 OCR 캐시(`/tmp/pcap/ocr_all.pkl`·`ocr_v3chat.pkl`, `../data/analysis/v3/ocrcache.py`로 생성)로 두 코드를 돌렸다. 기준 = `a0f338b`를 git worktree로 꺼내 `PYTHONPATH`로 지정.
묶음별 비교 스크립트 `../data/analysis/v3/compare_groups.py` (`PYTHONPATH=<패키지> python compare_groups.py <캐시1,캐시2> <out.json>`).

| 평가셋 | 기준 10-22 | v3.6 | v3.7 | 성격 |
| --- | --- | --- | --- | --- |
| v2c 84장 (정답 198) | 72 | 6 | 6 | 독립(v3.6) |
| v3chat 단서 있음 8 · 없음 30 | 8 · 23 | 8 · 23 | **1 · 3** | 독립(v3.7, 규칙 완성 뒤 생성) |
| v3auto 코드·문서 37 | 9 | 9 | 9 | 다른 출처 — 개선 없음 |
| v3auto 채팅 30 | 19 | 20 | 5 | v3.7 개발용 |
| v1·v2·v2b test 819 | 252 | 17 | 17 | 여러 번 봄 |
| 전체 1,716 / 잘못 가린 박스 | 551 / 511 | 91 / 137 | **49 / 142** | |

- 새 평가셋: **v3auto**(65장, `../data/evalset_capture/v3auto.py`) — 오픈소스 문서·코드·설정(Homebrew·npm·VS Code 확장)의 비밀번호 예시 자리 37개 + KDPII 대화 30개.
  **v3chat**(53장, `v3chat.py`, SEED 99000) — v3auto가 안 쓴 KDPII 대화 423개에서 단서 있음 8·단서 없음 30·시크릿 없는 대화 15. 둘 다 헤드리스(창 안 뜸).
- **다음 대화 평가셋은 v3auto·v3chat manifest의 `source_path` 대화를 빼고 만들 것.** test 분할은 대부분 여러 번 봤다 — 다음 독립 평가는 새 데이터로.
- 남은 약점: DB 아닌 스킴 URL 비밀번호(`smb://`, `https://user:pw@`)와 사용자명이 username·user면 예시로 보는 정책(v3auto 9개 중 3개는 평가셋 쪽 실수),
  대화 속 소문자+숫자 비밀번호(일부러 제외), `ctx-neighbor`가 좌우 말풍선에서 안 도는 문제(추정), 영문 대화.

### 2026-10-28 — v3.4 → v3.6 (작업기록 `../data/작업기록_2026-10-28_v3.4.md`)

| 처음 보는 화면 | 기준선 | v3.3 | v3.4 | v3.6 |
| --- | --- | --- | --- | --- |
| v2 test 새 85장 (실제 창, 모든 종류) | 22.4% | 6.3% | **5.9%** (OCR 기준 4.7%) | 1.9% (사후) |
| 새 화면 v2c 84장 (브라우저, v3.6 동결 뒤 생성) | 36.4% | 4.0% | 3.5% | **3.0%** (OCR 기준 0/107) |

- 평가기(`../data/analysis/v3/evaluate.py`): `miss_rate_read`(주 KPI), `fp_box_rate_adj`(라벨 누락 보정), manifest는 `evalset/*/manifest.jsonl` 전부 읽음.
- 새 평가 화면 만들기(창 없이): `../data/evalset_capture/headless_browser.py --start <새 번호> --out evalset/<새 폴더>` → `pixelclean.data.evalset_label label` → `ocrcache.py`.
  v2b(500~583)·v2c(600~683)는 이미 썼다. **다음 버전은 700번 이후로 새로 만들어 동결 뒤 한 번만 잴 것.**
- 주요 변경: 줄바꿈 이어 다시 보기(`pipeline._rejoin_wrapped`), 내어쓰기·이음표 줄바꿈, 표 머리글(공백 하나·`I` 구분자)·SQL 튜플(`layout-sql`)·REPL(`layout-repl`),
  숫자 없는 생성 비밀번호(`_random_alpha`·`_symbolic_pw`, 라벨·키워드 자리 한정), 판별 뒤 보정(`filter._contaminated_placeholder`·`_symbol_secret`), 키 이름 example/sample → placeholder.
- 알려진 결함: 줄바꿈 꼬리 잇기 (a)가 보조 클래스 스팬이 있는 조각을 건너뛴다(v2c 미탐 1건). 판별기 재학습은 하지 않았다(가중치 md5 b25db20a…).

### 2026-10-27 — 상용화 강건화 (작업기록 `../data/작업기록_2026-10-27_상용화.md`, 모델 카드 [MODEL_CARD.md](MODEL_CARD.md))

기준선 = 10-23 커밋(6f08f16). 배포판 = **v3.3**. 독립 평가는 개발 중 보지 않은 실화면 두 가지뿐이다(나머지는 dev·외부·회귀).

| 평가 | 기준선 | 최종 |
| --- | --- | --- |
| **잠금 test v1 98장** 미탐 / 오탐 박스 (v3.1 동결판, 1회) | 28.6% / 17.2% | **5.7% / 3.4%** |
| **v2 test 새 55장** 미탐 / 오탐 박스 (v3.3, 아무도 안 본 데이터) | 35.3% / 14.0% | **12.5% / 4.5%** |
| v1 dev 미탐 / 이미지 변형 6종 (dev, 낙관적) | 25.0% / 23.9~30.7% | 1.1% / 2.3~4.5% |
| ScreenLeak 공개 샘플(외부) 미탐 / 오탐 박스 | 0/11 / 2.5~10% | 0/11 / 0% |
| MSR test F1 (노이즈 0%·3%) | 0.857 · 0.835 | **0.880 · 0.870** |
| 시크릿 없는 실제 텍스트 5만 조각 마스킹 스팬 | 5,652 | **243** |
| 합성 텍스트 ablation MVP 미탐 (holdout·노이즈 3%) | 30/600 | **9/600** |

바뀐 것 요약 (자세한 표는 작업기록):
- **10-25·26 규칙 재구현**: 원본 `structural.py`·`filter/__init__.py`가 iCloud에서 오지 않아 `tests/test_layout.py`·`test_structural.py`를 명세로 다시 썼다(v1 dev에서 원본과 같은 10/88).
- **줄바꿈 오탐**: `extend_wrapped`가 .env 다음 줄 키·프롬프트·히스토리 번호를 꼬리로 붙이던 것 → 좌표 블록은 `continue_wrapped_lines`만, 꼬리 판정 `rules/wrap.py`. gitleaks 줄 넘김 재검사도 같은 판정으로 자른다.
- **OCR 관용**: 입력 정규화(`– “ ” × ：`), `provider-ocr`(구분자가 공백·점·`--`로 깨진 공급자 키), 접속 문자열(한글 뒤 스킴·비밀번호 속 공백·`@`→`a`·IP 호스트), `-p'…'` 붙은 플래그, `curl -u "u:p"`, URL 기본 인증.
- **정밀도**: PEM 머리줄 제외·블록 간 PEM은 본문 줄만, 시크릿 > 개인정보 병합 우선순위, 코드 식·파일 이름·경로·버전 제외, 개인정보 규칙(카드·전화·주민번호) 실제 형식 요구, 예시 자격증명 placeholder.
- **Stage 2 v3.1**: 규칙 계열·해시 접두·단어다움 피처 + 절차적 합성(`data/synth/procedural.py`) + MSR(후보 생성기로 rule_id 맞춤) + 실측 노이즈. `models/stage2_lgbm.txt`를 교체(이전 것은 `stage2_lgbm_v2_36feat.txt`, 로더가 피처 수로 자동 판별).
- **도구**: `python -m pixelclean.cli mask|scan`, API·`/health`에 `model_version`. 평가 도구는 `../data/analysis/v3/`(OCR 캐시·재평가·변형·오탐 코퍼스·MSR 비교).
- 테스트: `tests/test_ocr_robust.py`·`tests/test_precision.py` 신규, PEM 테스트 2개를 새 정책에 맞춤 → **230 passed / 3 skipped**.
- 판 이력: v3.1(첫 동결·공식 잠금 테스트) → v3.2(잠금 테스트 실패 유형 사후 패치) → v3.3(dev 버그 3개, 배포판). 결과 스냅숏은 `results_2026-10-27/v31_frozen`·`v32_frozen`.

### (이하 2026-10-11~22 기록 — 전부 합성 데이터)

### 템플릿 누출 없이 잰 수치 (2026-10-11, `--split holdout`)

학습에 쓰지 않은 홀드아웃 템플릿 300화면, OCR 노이즈 3% 주입. **이게 보고용 숫자다.**
홀드아웃 = `templates.py::HOLDOUT` = `terminal/3, terminal/5, terminal/7, ide/2, ide/5, browser/2, chat/2, chat/4`
(전체 24개 중 8개. terminal/7·ide/5는 접속 문자열·개인 키를 홀드아웃에 넣으려고 추가한 평가 전용 템플릿).
Stage 2는 학습 템플릿으로만 다시 학습한 `models/stage2_lgbm_holdout.txt`(`PIXELCLEAN_STAGE2_MODEL`로 지정).

| 모드 | 재현율 | 오탐률 | 무누출 | api_key | token | password | 접속 문자열 | 개인 키 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 룰 | 0.495 | 2.2% | 0.050 | **0.00** | 0.62 | 0.00 | 0.87 | 0.93 |
| 룰 + 엔트로피 | 0.704 | 12.5% | 0.327 | 0.89 | 0.99 | 0.00 | 0.87 | 0.96 |
| 전체(+ 오탐 필터, Stage 1 없음) | 0.702 | **0.4%** | 0.320 | 0.87 | 0.99 | 0.00 | 0.87 | 0.96 |

재현율 열은 PII 포함 전체 집계다(phone 0.96, email 1.00). MVP 5종만 따로 집계하는 출력은 아직 없다.
**password는 모든 모드에서 0.00** — 무형식 비밀번호는 룰·엔트로피로 못 잡는다. Stage 1 또는 구조 기반 후보 생성기가 메울 자리다.

같은 조건에서 **학습 템플릿**(`--split train`)으로 재면 룰의 api_key가 0.95가 된다.
→ **템플릿을 바꾸면 룰이 훨씬 더 무너진다는 뜻이다.** 특히 api_key는 홀드아웃에서 0.00인데, 홀드아웃 템플릿이
gitleaks 규칙에 없는 키 형식을 쓰기 때문이다. 엔트로피가 0.91로 건져 낸다.

> **이 대비가 우리 주장의 가장 강한 근거다.** "룰은 본 적 있는 형식만 잡는다"를 같은 코드·같은 시드로 보여 준다.

> ✅ 홀드아웃이 MVP 5종을 모두 덮는다(2026-10-11 템플릿 2개 추가). 확장 클래스(rrn·account·card·name·address)는
> 여전히 홀드아웃 정답 0건이다 — 확장 1단계에서 보강할 것.

### CPU 예비 Stage 1 (2026-10-11, 1에폭·1,500행 — 방향 확인용, 보고용 아님)

`models/stage1_cpu_v2`(KoELECTRA, `synth_train_v2.jsonl`에서 1,500행만 1에폭). 같은 홀드아웃 300화면·노이즈 3%.

| 모드 | 재현율 | 오탐률 | 무누출 | api_key | token | password | 접속 문자열 | 개인 키 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 룰 + 문맥 모델 | 0.854 | 75.2% | 0.657 | 0.08 | 0.92 | **0.94** | 1.00 | 1.00 |
| 전체(+ 오탐 필터) | 0.939 | 65.8% | 0.857 | 0.87 | 1.00 | 0.86 | 1.00 | 1.00 |

- **password 0.00 → 0.94.** 룰 계열이 원리적으로 못 잡는 무형식 비밀번호를 문맥 모델이 처음 보는 템플릿에서도 잡는다.
- **오탐 66%는 덜 익은 모델 + recall 쪽 임계값 탓.** GPU 본학습(6,000화면·5에폭) 뒤 다시 재고, 미탐·오탐 곡선으로 임계값을 정할 것.
- 학습 템플릿에서는 룰+모델 재현율 0.999 — 홀드아웃 0.854와의 차이가 외운 정도다.

### 구조 기반 후보 생성기 (2026-10-11 밤) — 계획서의 '주역'을 드디어 구현, 모델 없이 미탐 7%

`detect/rules/structural.py`. 값의 형식이 아니라 **자리**(할당문·UI 라벨·플래그·헤더·URL·한국어 조사·계정/비번 쌍)로 후보를 뽑고,
키워드는 **편집거리 1~2 퍼지 매칭**(OCR 혼동 쌍은 거리 0)으로 찾는다. ablation의 `rules+struct` 행 = 강화판 룰. `full`에도 포함.
홀드아웃 300화면 · 노이즈 3% · **MVP 5종** · Stage 1 없음:

| 모드 | recall | 미탐 | 오탐 | 무누출 | api_key | token | password | 접속 문자열 | 개인 키 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 룰 (충실판) | 0.392 | 61% | 0.0% | 0.05 | 0.00 | 0.62 | 0.00 | 0.76 | 0.93 |
| 룰 + 엔트로피 | 0.637 | 36% | 14.1% | 0.32 | 0.89 | 0.98 | 0.00 | 0.76 | 0.96 |
| **룰 + 구조 후보 (강화판)** | **0.902** | **9.8%** | **1.6%** | 0.81 | 1.00 | 0.83 | **0.96** | 0.76 | 0.93 |
| **전체 (Stage 1 없음)** | **0.930** | **7.0%** | **0.2%** | 0.86 | 0.87 | 0.97 | 0.95 | 0.75 | 0.96 |

- 룰 대비 **+54%p**. 비밀번호 0.00 → 0.96, api_key(UI 라벨 "Client Secret <hex>") 0.00 → 1.00. 문맥 모델이 외워서 못 하던 일을 룰이 한다.
- 학습 템플릿에서도 강화판 0.870 / 전체 0.880 — 홀드아웃과 비슷하다. **외운 게 아니라 자리를 보는 것**이라 템플릿에 덜 민감하다.
- `ablation`이 이제 **"MVP 미탐 (타입/자리)"**를 찍는다. 홀드아웃에서 남은 미탐: token/line_start 33(슬랙 토큰이 줄에 혼자 — 자리가 없어
  gitleaks·엔트로피 몫), connection_string/other 13(노이즈가 `scheme://`을 깨서 _CONN 정규식 실패), password/other 7.
- 전체 행에서 api_key/label 11건이 새로 빠진다: **Stage 2(MSR LightGBM)가 "Client Secret <hex>"를 hash_or_id로 내린다.** 후보 생성기가 자리 증거를
  줬는데 Stage 2가 값 모양만 보고 뒤집는 것 — struct 후보에 자리 증거를 Stage 2 피처로 넘기는 게 다음 수.
- 선행 기법과의 관계: 키워드+할당문 후보 추출은 detect-secrets `KeywordDetector`·MSR 2026 `regex+entropy+keyword+heuristic` 베이스라인과 같은 계열.
  **OCR 퍼지 키워드·UI 라벨·한국어 조사·계정/비번 쌍은 우리 것**(§11 "선행연구 공백").
- 미탐 3% KPI까지 남은 3.5~7%p는 Stage 1(실제 텍스트로 재학습 중)과 템플릿 확장이 메워야 한다.

### 전 조합 비교 (2026-10-11 심야, 서버 `gpu_run.sh eval`, v5 코드) — **결론: 제품은 Stage 1 없이**

홀드아웃 300화면 · 노이즈 3% · **MVP 5종 · full 행**. 구조 후보 생성기는 전 행에 포함.

| Stage 1 | Stage 2 | recall | 미탐 | 오탐 | 무누출 | password |
| --- | --- | --- | --- | --- | --- | --- |
| **없음** | LightGBM | **0.930** | **7.0%** | **0.2%** | **0.86** | 0.95 |
| koelectra (합성만) | LightGBM | 0.897 | 10.3% | 2.3% | 0.81 | 0.90 |
| koelectra_msr (MSR+합성) | LightGBM | 0.887 | 11.3% | 1.4% | 0.78 | 0.95 |
| xlmr | LightGBM | 0.898 | 10.2% | 10.0% | 0.80 | 0.94 |
| koelectra | cross-encoder | 0.800 | 20% | 23% | 0.66 | 0.69 |
| koelectra_msr | cross-encoder | 0.780 | 22% | 18% | 0.61 | 0.70 |

- **Stage 1을 켜면 recall이 떨어졌다** — 합집합이라 떨어질 수 없는데 떨어졌다 = 병합 버그. `merge_spans`에서 정확한 룰 스팬이 이기면
  모델 스팬의 **나머지 구간을 통째로 버렸다**(한 줄에 시크릿 둘, 모델이 하나로 덮고 룰이 하나만 잡은 경우). → 나머지 조각을 남기도록 고침(테스트 추가).
  고친 뒤 Stage 1 행을 다시 재야 한다.
- **koelectra_msr(실제 텍스트 학습)은 효과 있음**: 모델 단독 오탐 70% → 29%, 전체 오탐 2.3% → 1.4%. 단 모델 단독 recall 0.74 → 0.59로 보수적.
  외움 격차도 거의 사라짐(학습 템플릿 0.907 vs 홀드아웃 0.887) — 구조 후보가 recall을 들고 있어서다.
- **cross-encoder는 파이프라인 안에서는 실패**(MSR F1 0.914인데 오탐 18~31%, password 0.69). Stage 1이 뿌리는 후보와 합성 비밀번호를
  학습 때 거의 안 봤다. 기본 Stage 2는 LightGBM 유지. 재학습하려면 파이프라인 후보(Stage 1 출력 포함)로 학습 데이터를 만들어야 한다.
- **제품 구성 결정: 룰 + 구조 후보 + 엔트로피 + LightGBM, Stage 1 없음.** GPU 불필요, CPU 수 ms. Stage 1은 병합 수정 후 재측정해서
  "더해 주는 게 있으면" 정밀 모드 옵션으로.

### 시연 점검 (2026-10-22) — 접속 문자열 면제, 서버 예열, 시연 스크립트

- **접속 문자열을 Stage 2가 뒤집던 문제**: `conn-string` 룰(`scheme://user:pass@host`)은 신뢰도 0.9라 일반 경로로 가서 MSR 판별기가
  hash_or_id로 내렸다(시연 이미지에서 재현). 형식 자체가 증거이므로 공급자 규칙과 같은 면제 경로로(`filter/__init__.py`).
  홀드아웃 MVP 전체 행: recall 0.937 → **0.947**, 접속 문자열 0.75 → 0.89, 오탐 0.0%, 무누출 0.90.
- **첫 요청 5초**: 서버 예열이 `detect(["warmup"])`라 후보가 안 생겨 Stage 2(LightGBM)가 로드되지 않았다 → 가짜 토큰·비밀번호 텍스트로 예열.
  첫 요청 detect 5,036ms → 53ms. OCR은 1440×1200 기준 1.8~2.7초(CPU 8코어) — 2초 KPI의 병목은 여전히 OCR.
- **시연**: `python scripts/demo.py [--noise]` — 텍스트 5개(터미널 .env, UI 표, 한국어 채팅, OCR로 깨진 키워드, curl 헤더)를
  룰 / 룰+구조 / 전체 세 모드로 비교. 브라우저 시연은 `uvicorn` + 백업 프론트(`../pixelclean_web_backup_20261022`에서 `npm run dev`), 합성 이미지는
  `data/synth/render.py`로 만들면 된다(가짜 값만).
- **스팬 꼬리 넓히기**(`pipeline.py::extend_wrapped`): OCR이 긴 토큰 안의 `_`를 공백으로 읽어 JWT 서명 꼬리(`L9WXuHM G1cON`)가
  화면에 남았고, 줄바꿈된 접속 문자열의 둘째 줄(`306/app`)도 남았다(브라우저 시연에서 발견). 판별이 끝난 시크릿 스팬(20자 이상)만,
  같은 줄의 값 조각(숫자 또는 대소문자 혼합, `--옵션` 제외)과 다음 줄 앞머리까지 넓힌다. 다음 스팬을 넘지 않는다.
  홀드아웃 full: recall 0.947 → 0.950. `tests/test_extend.py`.
- 알려진 사소한 것: curl 헤더의 JWT가 `api_key`로 표기된다(gitleaks에서 같은 구간에 두 규칙이 겹쳐 먼저 온 규칙의 타입을 씀). 마스킹에는 영향 없음.

### 마지막 라운드 (2026-10-11 심야) — Stage 2 36피처, 접속 문자열 OCR 관용, MSR 키워드 채굴

- **Stage 2 피처 24 → 36**: 자리(slot) one-hot 9개 + 직전 키워드 타입 3개(`features.py::SLOTS`, `_slot_features`). "Client Secret <hex>"를 값
  모양만 보고 해시로 뒤집던 문제를 막는다. **옛 모델 파일과 호환되지 않는다** — 24피처 모델은 `*_24feat.txt`로 백업. 기본 `stage2_lgbm.txt`는
  `train_msr --with-synth 2000 --stage1 <Stage 1>`로 재학습: 이제 합성 후보에 **구조 후보 생성기와 Stage 1이 실제로 뿌린 후보**(쓰레기 포함)가 들어간다
  (`filter/train.py::candidates(stage1=, use_struct=)`). MSR test F1 0.849 → **0.857**.
- **접속 문자열 정규식 OCR 관용**(`p0stgres://`, `mysq1;//`): 룰+구조 미탐 9.8% → 8.5%.
- **키워드 채굴**: MSR train에서 진짜 시크릿 직전 단어의 양성비율을 세어(`scratchpad/mine_keywords.py` 방식) ≥0.6인 것을 `KEYWORDS`에 추가
  (csrftoken, id_token, passkey, master_key, secret_key_base, dockerconfigjson, signature). **우리 템플릿이 아니라 외부 데이터에서 근거를 찾은 것만 넣는다.**
- 홀드아웃 300화면 MVP, Stage 1 없음: **recall 0.937, 미탐 6.3%, 오탐 0.0%**. CPU 예비 Stage 1 포함 시 오탐 14.2% → 8.3%.
- 남은 미탐 38건: 접속 문자열 12, `admin / X` 11(새 Stage 2가 `pair` 자리를 거부 — **학습 템플릿에 그 자리가 없다**), 노이즈로 깨진 키워드 9,
  토큰 혼자 3, PEM 헤더 깨짐 3.

> ⚠️ **홀드아웃은 이 시점부터 개발셋이다.** `pair` 자리와 한국어 조사 처리는 홀드아웃 미탐을 보고 만든 패턴이라 홀드아웃 수치는 그만큼 낙관적이다.
> 진짜 테스트는 (1) **다른 팀원이 작성한, 구현자가 보지 않은 새 템플릿 10~20개**, (2) 10월 마지막 주 실제 화면 평가셋. 보고서에 이 구분을 밝힐 것.

**다음 (데이터 쪽이 병목):** 팀원 템플릿 작성(학습 50+, 테스트 10~20) → Stage 1 줄 단위 게이팅 + 잔여 전문가 재학습(`stage1msr` 변형, GPU 1시간) →
SecretBench·bigcode-pii 신청 → 10월 말 평가셋.

### GPU 본학습 Stage 1 (2026-10-11 저녁, aikusrv02 TITAN Xp) — 템플릿을 외웠다

`synth_train_v2.jsonl` 6,000화면 · 5에폭 · 노이즈 3% · fp32. 둘 다 인도메인 검증은 1에폭에 recall 1.0.
같은 홀드아웃 300화면 / 학습 템플릿 300화면 (전체 클래스 집계, Stage 2 = MSR+합성 LightGBM).

| 모델 | 분할 | 룰+모델 recall | 룰+모델 fp | 전체 recall | 전체 fp | 전체 password |
| --- | --- | --- | --- | --- | --- | --- |
| KoELECTRA | 홀드아웃 | 0.831 | **71%** | 0.841 | 67% | 0.51 |
| KoELECTRA | 학습 템플릿 | 0.996 | 19% | 0.930 | 18% | 0.92 |
| XLM-R | 홀드아웃 | 0.780 | 53% | 0.763 | 33% | 0.25 |
| XLM-R | 학습 템플릿 | 0.988 | 8.5% | 0.982 | 1.8% | 0.95 |

- **학습 템플릿 vs 홀드아웃 차이가 곧 외운 정도다.** 데이터를 7배 늘려도(CPU 예비 1,500행 → 10,800행) 홀드아웃 오탐은 66% → 67%로 그대로.
  모델 크기·에폭 문제가 아니라 **텍스트 다양성 문제**다(템플릿 22개).
- **임계값으로는 못 고친다**: `eval/curve.py` 스윕에서 Stage 1 임계값 0.35 → 0.95로 올려도 오탐 78% → 56%, 미탐 ≤3% 조합 없음.
- **오탐의 정체** (`eval/ablation.py`가 이제 "오탐을 찍은 타입"을 찍는다, CPU 예비 모델·홀드아웃 100화면):
  룰+모델 오탐 901개 = token 290, 접속 문자열 180, email 135, api_key 132, address 119, 개인 키 109.
  → Stage 2(MSR)가 token·api_key·접속 문자열 오탐은 거의 다 거른다(290→18, 132→6, 180→4).
  → 남는 것: **email·address(확장 클래스, Stage 2가 안 봄 → MVP 집계에서 제외)**, **개인 키(코드가 Stage 2 면제)**.
- **Stage 1 오탐의 정체 = 가짜 개인 키.** 본학습 KoELECTRA 홀드아웃 룰+모델 MVP 오탐 1,300개 중 **private_key 986개(76%)**. 모델이 base64 비슷한
  긴 토큰과 PEM 옆 줄("kind: Secret")을 PEM 본문으로 찍는다. XLM-R은 token·api_key·private_key·password에 고루 퍼져 같은 수가 안 먹는다.
- **고친 것**: ① Stage 2에서 private_key 예측은 **BEGIN~END 블록 범위와 실제로 겹칠 때만** 유지, 아니면 hash_or_id로(`rules.pem_ranges`).
  "헤더가 ±200자 안"으로는 옆 줄이 통과했다(50건 잔존). ② `merge_spans`에서 정확한 룰 스팬이 모델 스팬과 겹치면 룰 경계를 유지
  (합집합이 옆 단어까지 번져 Stage 2가 딴 문자열을 판별 → 접속 문자열 0.25→0.60).
  CPU 예비 모델 기준 MVP 전체 행 오탐 43.9% → **13.7%**(private_key 오탐 0), recall 0.905.
- **아직 남은 것**: MSR Stage 2가 모델이 찍은 합성 비밀번호·접속 문자열을 일부 거른다(password 0.81→0.51). 실제 텍스트 오탐 vs 합성 recall의 트레이드오프.
- **다음 수(스크립트 준비됨, 서버에서 돌릴 것)**:
  `GPUS=1 bash scripts/gpu_run.sh stage1msr` — Stage 1을 **MSR 실제 이슈 텍스트(양성 4.4k + hard negative 15k 윈도우) + 합성**으로 재학습(`data/msr_to_stage1.py`).
  `GPUS=0 bash scripts/gpu_run.sh cross` — Stage 2 cross-encoder(`detect/filter/train_cross.py`), LightGBM F1 0.85를 넘는지.
  둘 다 끝나면 `eval`·`curve`로 다시 잰다. 보고용 표는 **"MVP 5종만" 표**다.

### MSR 2026 실제 텍스트 벤치마크 (2026-10-11) — 후보 진위 판별

GitHub 이슈 리포트에서 정규식이 뽑은 후보를 사람이 진짜/오탐으로 라벨링한 데이터(§11 논문 1번, CC BY 4.0, 신청 불필요).
**실제 유출 값이 들어 있어 저장소 밖에 둔다** (`PIXELCLEAN_MSR_DIR`, 로더 `data/loaders/msr.py`, 평가 `eval/msr.py`).
후보가 이미 주어지므로 **Stage 2 정밀도**를 재는 것이고, 정규식이 놓친 시크릿은 없어 재현율 평가는 아니다. OCR·한국어도 없다.

test.csv 8,123건(진짜 888). FPR = 오탐 / 전체 음성.

| 판별기 | precision | recall | F1 | FPR |
| --- | --- | --- | --- | --- |
| 엔트로피 ≥3.5 | 0.112 | 0.986 | 0.202 | 95.6% |
| gitleaks 룰 | 0.635 | 0.546 | 0.587 | 3.9% |
| Stage 2 — 합성만 학습 (`stage2_lgbm_holdout.txt`) | 0.138 | 0.911 | 0.239 | 70.1% |
| Stage 2 — MSR train으로 학습 (`stage2_msr.txt`) | 0.784 | 0.908 | 0.841 | 3.1% |
| Stage 2 — MSR train + 합성 4,000화면 (`stage2_msr_synth.txt` = 기본 `stage2_lgbm.txt`) | 0.836 | 0.864 | 0.849 | 2.1% |
| **Stage 2 cross-encoder** — KoELECTRA, (후보+문맥) 이진 분류, MSR train + 합성 2,000화면, 2에폭 (`models/stage2_cross`, 서버) | **0.902** | **0.926** | **0.914** | **1.2%** |

cross-encoder(`detect/filter/train_cross.py`, 2026-10-11 밤 GPU 42분): test+노이즈 3% F1 **0.908**(LightGBM 0.833), wild FPR **5.0%**(LightGBM 8.4%), wild recall 0.862(동일).
논문 CodeBERT 0.927에 근접. 임계값은 MSR val에서 recall ≥ 0.9 조건으로 0.25를 골랐다(`msr_eval.json`).
파이프라인에서는 `PIXELCLEAN_STAGE2_CROSS=models/stage2_cross`로 켠다 — 진위는 cross가, placeholder/irrelevant 구분은 LightGBM이 맡는다.
**CPU에서 후보당 수십 ms**라 2초 KPI 안에서 쓸 수 있는지는 확인 필요(ONNX int8 후보). 합성 홀드아웃에서 비밀번호 recall을 LightGBM보다 덜 깎는지도 확인 필요.

같은 test.csv에 OCR 노이즈 3%를 입히면: 룰 recall 0.546 → **0.500**, `stage2_msr_synth` F1 0.849 → **0.833**(recall 0.843).
**룰은 글자가 틀리면 바로 무너지고 피처 기반 판별기는 버틴다** — 우리 핵심 주장을 실제 텍스트로 처음 보인 수치다.

- **합성만으로 학습한 Stage 2는 실제 텍스트에서 쓸모가 없었다**(FPR 70%). 합성 후보는 거의 다 진짜라 "가짜처럼 보이는 진짜 후보"를 본 적이 없기 때문이다. MSR의 사람이 확인한 오탐 48,000개가 이걸 메운다.
- `stage2_msr_synth`는 우리 합성 홀드아웃에서도 성능이 유지된다(전체 recall 0.699·오탐 0.4%, 접속 문자열 0.85). MSR만으로 학습한 `stage2_msr`는 접속 문자열을 0.33으로 떨어뜨렸다 → **합성을 섞어야 한다.**
- 논문 수치(CodeBERT F1 92.7, 미세조정 LLM 94.5)보다 낮다. 우리는 24개 수작업 피처 + LightGBM이고, 그 차이는 Stage 1(KoELECTRA)이 후보 판별에도 참여하면 줄어들 것으로 본다 — 확인 필요.
- `test_wild.csv`(178 저장소, 양성 29/1,479)는 양성이 2%뿐이라 precision이 왜곡된다. FPR로 보면 룰 0.6%, `stage2_msr_synth` 8.4%, 합성 전용 34%.
- **2026-10-11 결정: 기본 Stage 2(`models/stage2_lgbm.txt`)를 MSR+합성 모델로 교체했다.** 이전 합성 전용 모델은 `models/stage2_synth_only.txt`로 남겼다(비교군).
  보고서에 "Stage 2는 외부 공개 데이터(MSR 2026 학습 분할, CC BY 4.0) + 합성으로 학습"을 밝힐 것. test·wild 분할은 `ROLES`가 학습을 막는다.

### 참고: 템플릿 누출이 있던 때의 수치 (2026-09-21, 더 이상 보고용 아님)

문맥 모델을 포함한 수치는 이때 것뿐이다. 학습·평가가 템플릿을 공유했으므로 **상한값**으로만 읽을 것.

| 모드 | 재현율 | 미탐률 | 오탐률 |
| --- | --- | --- | --- |
| 룰 | 0.540 | 46.0% | 1.1% |
| 룰 + 문맥 모델 | 0.933 | 6.7% | 21.2% |
| 전체(+ 오탐 필터) | 0.957 | 4.3% | 2.4% |

**오탐 필터가 결정적이다.** 오탐을 21.2%에서 2.4%로 줄이면서 재현율은 오히려 올렸다. 엔트로피가 올린 후보 중
진짜는 남고 해시·UUID는 걸러지기 때문이다. 이 경향은 홀드아웃에서도 그대로였다(18.0% → 0.2%).

### OCR 인식 모델 비교 (같은 이미지 24장, 시크릿 51개)

| 인식 모델 (PP-OCRv5) | 시크릿 무오류 생존율 | 한글 정확도 | 장당 시간(CPU) |
| --- | --- | --- | --- |
| 한국어 mobile | 0.57 | 0.991 | 2.0초 |
| 영어 mobile | 0.65 | 0 | 2.3초 |
| 중·영 server(대형) | 0.55 | 0 | 7.6초 |
| 한국어 + server 검출기 | 0.59 | 0.991 | 7.5초 |

**모델을 키워도 소용없다.** MVP에서 영문 모델 단일로 가기로 한 근거가 이 표다.

### 지연 (CPU 8코어)

탐지 자체는 2~5ms. 시간은 전부 OCR이다. 서버 단독 호출 시 OCR 1.07~1.56초, 브라우저 왕복 1.14초(900×220 이미지).

### 이 수치들을 믿으면 안 되는 이유

1. 실제 스크린샷은 **0장** 평가했다. 전부 합성 렌더다.
2. 홀드아웃 템플릿은 8개뿐이고, 값 생성기(fakes)를 학습과 공유한다 — "처음 보는 문맥"이지 "처음 보는 형식"이 아니다.
3. 정답 스팬의 1~4%는 OCR 단계에서 통째로 사라졌다. 모델이 완벽해도 복구 불가능한 하한이다.
4. 문맥 모델 수치는 아직 템플릿 누출이 있던 때 것뿐이다. GPU 본학습 후 `--split holdout`으로 다시 잴 것.

---

## 5. 구현하다 밟은 지뢰 (다시 밟지 말 것)

| 함정 | 증상 | 해결 |
| --- | --- | --- |
| **Go RE2 → Python 정규식 이식** | Go의 `\w`는 ASCII 전용인데 Python은 한글까지 매치한다. 시크릿 박스가 옆의 한글 단어로 번졌다 | `re.compile(..., re.ASCII)` 필수. `gitleaks.py`에 회귀 테스트 있음 |
| **OCR 검출기가 한 줄을 조각낸다** | 넓은 공백에서 줄이 쪼개져 `ghp_` + `_eNx...`로 나뉘고, 그냥 이으면 공백·중복 문자가 끼어 정규식이 깨진다 | `blocks/merge.py::join_fragments` — 검출 박스가 아니라 **문자 박스 간격**으로 공백 여부를 판단 |
| **PEM 키가 깨진다** | OCR이 `-----BEGIN`을 `-BEGIN`으로 읽고, 헤더·본문·푸터가 다른 블록으로 갈린다 | 대시 개수에 관대한 정규식 + `find_pem_across_blocks()` 블록 간 추적 |
| **OCR 방향 분류기** | 한글 줄을 180도 뒤집어 읽는 오분류 발생 | `Global.use_cls=False`. 스크린샷은 회전이 없다 |
| **엔트로피 토큰화** | `=`를 토큰 문자에 넣으면 `KEY=value` 전체가 한 토큰이 된다 | base64 패딩 위치에서만 허용 |
| **TITAN Xp에서 fp16** | Pascal은 Tensor Core가 없어 fp16이 fp32의 1/64 속도. 켜면 느려진다 | `train.py::use_fp16()`이 compute capability 7.0 미만이면 자동으로 끈다 |
| **transformers 5** | `warmup_ratio` 인자가 없어졌다 | `warmup_steps`로 직접 계산 |
| **주민번호 체크섬** | 2020-10 이후 발급분은 뒷자리가 난수라 체크섬이 안 맞는다 | 탈락시키지 말 것. 신뢰도만 낮추는 소프트 피처 |

---

## 6. 알려진 결함과 미구현

### 반드시 고쳐야 하는 것

1. ~~학습·검증 분할이 행 단위다~~ → **2026-10-11 해결됨.** `templates.py`에 `SPLITS = ("all", "train", "holdout")`과 홀드아웃 템플릿 집합이 생겼고, `build.py`는 기본값이 `--split train`이며 JSONL에 `templates`를 기록한다. `model/train.py`는 **화면 단위**로 나누고 홀드아웃 템플릿이 학습에 섞이면 `PermissionError`로 막는다. 보고 수치는 `ablation --split holdout`으로 낸다.
   → 홀드아웃 MVP 5종 보강도 완료. 기존 `data/synth_text.jsonl`·`synth_smoke.jsonl`은 `templates` 필드가 없어 학습 로더가 거부한다.
   GPU 학습용은 `data/synth_train_v2.jsonl`(`build --text-only --split train --n 6000 --seed 1`).
2. **계약 v1.1 미반영.** `docs/contracts.md`는 썼지만 서버·프론트가 아직 따르지 않는다. `/meta` 엔드포인트 없음, `span_id` 발급 안 함(줄바꿈된 JWT의 박스 하나를 꺼도 나머지가 남는다), 업로드 상한이 백엔드 15MB / 프론트 25MB로 어긋나 있다.
3. **`data/label_map.yaml`의 KDPII·SPY 레이블은 추정이다.** 원본 데이터 없이 작성했다. 팀의 기존 로더와 대조해 교체할 것.
4. **사업자번호 클래스가 임시다.** 택소노미에 자리가 없어 `employee_id`로 넣어 뒀다. 팀 확정 필요.

### 아직 안 만든 것 (우선순위 순)

| 순위 | 항목 | 왜 |
| --- | --- | --- |
| 1 | **미니 평가셋 50장** | 실제 분포 수치가 0이다. 모든 추정이 여기서 실측으로 바뀐다 |
| ~~2~~ | ~~구조 기반 후보 생성기~~ | **2026-10-11 구현됨** (`detect/rules/structural.py`, §4). 남은 일: struct 자리 증거를 Stage 2 피처로, 접속 문자열 노이즈 내성 |
| 3 | **라벨링 모드(프론트)** | 평가셋 500장 제작 생산성이 여기 달렸다 |
| 4 | 템플릿 10배 확장 | 현재 22개뿐이라 암기 위험 |
| 5 | 후보 줄 확대 재인식 | OCR 손실 줄이기 |
| 6 | GPU 본학습 (KoELECTRA-base, cross-encoder) | |
| 7 | 로컬 실행 패키징, ONNX 경량화 | 2초 KPI는 사용자 CPU에서 지켜야 한다 |
| 8 | PaddleOCR 검증 | 큰 기대는 금물 — 같은 PP-OCRv5 모델의 ONNX 변환본이다 |

---

## 7. 꼭 지켜야 할 제약

- **마스킹은 단색 박스만.** 블러·모자이크는 구현하지 말 것. 복원 공격 대상이다.
- **내보내기는 새 캔버스에 재인코딩.** 원본 파일 바이트를 재사용하면 메타데이터와 잘린 영역이 남는다(aCropalypse).
- **무저장.** 이미지와 OCR 텍스트를 디스크·로그·API 응답에 남기지 않는다. 로그 허용 목록은 유형·개수·지연·모델 버전뿐이고 `tests/test_server.py`가 강제한다.
- **평가용 데이터는 학습 금지.** KDPII·SPY·평가셋 500장. `data/loaders.check_role`이 코드로 막는다.
- **테스트·합성 데이터의 시크릿은 전부 가짜 값.** `data/synth/fakes.py`가 런타임에 난수로 만든다. 실제 키를 코드나 픽스처에 넣지 말 것.
- **라이선스 금지 목록:** Piiranha(NC-ND), EXAONE(NC), OmniParser 검출기(AGPL), macshot 코드 직접 포함(GPLv3).

---

## 8. GPU 서버 (aikusrv01~04)

TITAN Xp 12GB × 2, CUDA 12.0, Ubuntu 22.04.

- **fp16·bf16 쓰지 말 것.** Pascal에는 Tensor Core가 없다. 코드가 자동으로 끄지만 새 스크립트를 쓸 때도 같은 규칙을 지킬 것.
- **12GB 두 개이지 24GB가 아니다.** 모델을 키우는 용도가 아니라 실험을 둘씩 병렬로 돌리는 용도다.
- HF Trainer는 보이는 GPU를 전부 잡아 DDP로 돈다. 두 실험을 동시에 띄우려면 반드시 지정할 것:

```bash
CUDA_VISIBLE_DEVICES=0 python -m pixelclean.detect.model.train --model monologg/koelectra-base-v3-discriminator --out models/a
CUDA_VISIBLE_DEVICES=1 python -m pixelclean.detect.model.train --model xlm-roberta-base --out models/b
```

- 서버에서 가장 먼저 확인할 것: `torch.cuda.get_device_capability()`가 `(6, 1)`을 돌려주는지. 최신 PyTorch가 Pascal 지원을 뺐다면 cu121 계열로 설치한다.

---

## 9. 다음 사람이 첫 주에 할 일

1. **환경을 세우고 테스트 51개를 통과시킨다.** 여기서 막히면 이 문서 2절로 돌아갈 것.
2. **미니 평가셋 50장을 만든다.** 실제 개발 화면을 캡처하되, 민감정보는 전부 가짜 값으로 바꿔 넣는다. 합성 템플릿에 없는 앱·화면을 쓴다.
3. **그 50장에서 룰 베이스라인과 OCR 손실률을 잰다.** `pixelclean.eval.e2e`를 참고해 평가 실행기를 만든다.
4. **그 숫자가 나오면 KPI 달성 가능성이 추정에서 실측으로 바뀐다.** 미탐 3%가 가능한지, 임계값을 어디 둘지가 그때 결정된다.

이 순서를 바꾸지 말 것. 모델을 먼저 키우면 무엇이 나아졌는지 잴 자가 없다.

---

## 10. 열려 있는 질문

- 미탐 3%와 오탐 10%를 동시에 맞출 수 있는가 → 5주차 미탐·오탐 곡선으로 판단
- 서브워드 토큰화 + 오프셋 매핑 vs 문자 단위 입력 → 소형 모델로 CPU에서 비교 가능
- 로컬 CPU에서 2초를 지킬 수 있는가 → 검출 해상도 제한 + ONNX int8 필요
- SecretBench·bigcode-pii 사용 승인이 나는가 → 6주차까지 미승인 시 공개 코드에서 negative 직접 수집
- ~~`SECRET_KEYWORDS`에 `pass`가 없다~~ → **해결됨.** `_pass`, `pass=`, `pass:`를 추가했다(`pass` 단독은 bypass·compass에 걸려 제외).

---

## 11. 선행 연구 — 무엇을 어떤 순서로 읽을 것인가

전체 목록·검증 상태·라이선스는 [docs/RELATED_WORK.md](RELATED_WORK.md)에 있다. 여기서는 **읽는 순서**만 정한다.

한 번에 다 읽지 말 것. 필요한 시점에 필요한 논문만 읽는 것이 훨씬 효율적이다.

### 1단계 — 지금 당장 (2편, 약 2시간)

| 순서 | 논문 | 읽는 이유 | 읽는 법 |
| --- | --- | --- | --- |
| 1 | **Secret Leak Detection in Software Issue Reports using LLMs** (MSR 2026, [arXiv:2410.23657](https://arxiv.org/abs/2410.23657)) | **우리와 구조가 같은 논문이다.** 정규식 후보 추출 + 문맥 분류 2단. 비코드 텍스트에서 정규식 F1 12.8%라는 우리 핵심 논거의 출처 | 전체. 특히 Table 13(정규식 vs 모델 비교)과 파이프라인 그림 |
| 2 | **Lights, Camera, Action!** (KDD 2021, [arXiv:2108.02899](https://arxiv.org/abs/2108.02899)) | OCR 오류가 NER에 주는 영향의 **구체 수치**. 우리 KPI를 텍스트 기준·이미지 기준으로 나눈 이유 | Table 1·4·5만 봐도 충분 |

> 이 둘을 읽고 나면 "우리가 왜 이 구조로 가는가"를 남에게 설명할 수 있다. 발표 질의응답의 80%가 여기서 해결된다.

### 2단계 — 평가셋 50장 만들기 전 (2편, 약 2시간)

| 순서 | 논문 | 읽는 이유 |
| --- | --- | --- |
| 3 | **LeakageBench** ([arXiv:2609.02207](https://arxiv.org/abs/2609.02207)) | 스크린샷 포함 문서 이미지 500장에 PII를 주석한 선례. **"한 건만 놓쳐도 그 페이지는 안전하지 않다"는 문서 단위 지표** 설계를 그대로 참고할 수 있다. 평가셋 주석 포맷을 정하기 전에 읽을 것 |
| 4 | **The Silent Spill** ([arXiv:2602.21826](https://arxiv.org/abs/2602.21826)) | 렌더링 + OCR로 실제 유출을 측정한 연구. 우리 파이프라인과 거의 같다. 문제 실재성 근거이자 서론 1순위 인용 |

### 3단계 — 모델 학습에 들어갈 때 (2편, 약 2시간)

| 순서 | 논문 | 읽는 이유 |
| --- | --- | --- |
| 5 | **NAT: Noise-Aware Training** (ACL 2020, [aclanthology.org/2020.acl-main.138](https://aclanthology.org/2020.acl-main.138/)) | **우리 핵심 가정의 근거.** 단 "실제 OCR 오류 분포를 추정해 모사"하는 것이 조건이다. 읽고 나면 `data/augment.py`를 왜 고쳐야 하는지 안다(§3.1을 특히 볼 것) |
| 6 | **A Comparative Study of Software Secrets Reporting by Secret Detection Tools** (ESEM 2023, [arXiv:2307.00714](https://arxiv.org/abs/2307.00714)) | **Gitleaks 재현율 88% / 정밀도 46%** — 우리 룰 베이스라인의 기준점. 코드 기준 수치이므로 OCR 텍스트에 그대로 옮기면 안 된다는 점도 함께 |

### 4단계 — 발표·보고서 쓰기 전 (3편, 약 3시간)

| 순서 | 논문 | 읽는 이유 |
| --- | --- | --- |
| 7 | **Keys on Doormats** (CCS 2026, [arXiv:2603.12498](https://arxiv.org/abs/2603.12498)) | Tier-1 학회에서 "정적 분석은 놓치고 렌더링해야 보인다"를 입증. 우리 접근의 최강 인용 |
| 8 | **On the (In)effectiveness of Mosaicing and Blurring** (PoPETs 2016) | 단색 박스 원칙의 peer-reviewed 근거. 심사에서 "왜 블러를 안 쓰나" 물으면 이 논문으로 답한다 |
| 9 | **Pushed by Accident** (USENIX Security 2023) | 개발자 109명 설문. **약 30%가 유출 경험, 도입 장벽이 낮은 도구를 원한다** — 로컬 실행·무저장 결정의 사용자 근거 |

### 여유가 있을 때 (선택)

| 논문 | 언제 |
| --- | --- |
| **CharBERT** (COLING 2020) | 서브워드 vs 문자 단위 ablation을 설계할 때. 결론은 "둘 중 하나"가 아니라 **융합**이다 |
| **KDPII** (IEEE Access 2024) | 확장 1단계(한국어)에 들어갈 때. **"universal PII는 쉽고 한국어 특화가 어렵다"**는 결론이 MVP 축소 결정을 정당화한다 |
| **CAPED** ([arXiv:2606.12666](https://arxiv.org/abs/2606.12666)) | 과도 마스킹의 유용성 비용을 논할 때 |
| **Boundary-Mutation Testing** ([arXiv:2609.02983](https://arxiv.org/abs/2609.02983)) | gitleaks 룰을 손볼 때. **크리덴셜이 하이픈으로 끝나면 탐지율 0.99 → 0.52** |

### 읽지 말 것 / 인용하지 말 것

조사 중 **계획서에 인용했지만 학술 문헌이 아닌 것 두 건**을 발견했다.

| 항목 | 판정 | 대응 |
| --- | --- | --- |
| **"Separating Secrets from Placeholders"** | **해당 제목의 논문이 존재하지 않는다** | 인용 금지. placeholder 구분 근거는 MSR 2026 / ESEM 2025 / COMSNETS 2020 |
| **ScreenLeak** | 논문이 아니라 GitHub 레포(`screenpipe/screenleak`) | "non-peer-reviewed open benchmark"로만 표기. 학술 대응물은 LeakageBench·WebPII |
| `screenpipe/pii-redactor` 모델 | **CC BY-NC 4.0** | **사용 금지** — Piiranha·EXAONE과 같은 범주 |

제출한 HWP 5쪽본에는 둘 다 수치 인용 없이 데이터셋 이름으로만 남아 있어 수정할 필요가 없다.
다만 **Claude Docs 계획서 v2에는 그대로 남아 있으므로** 발표 자료를 만들 때 고칠 것.

### 조사가 만든 할 일

1. **`data/augment.py`의 혼동표를 실측으로 캘리브레이션할 것.** NAT 논문은 실제 OCR 오류 분포를 모사하는 것을 전제로 효과를 보였는데, 우리 표는 손으로 쓴 것이다. 렌더 → OCR 파이프라인이 있으므로 (원문 문자, OCR 출력 문자) 쌍을 모아 실제 혼동행렬을 뽑을 수 있다.
2. ~~MSR 2026 이슈 리포트 벤치마크를 ablation에 추가할 것.~~ → **2026-10-11 완료.** `eval/msr.py`, 수치는 §4. 파일은 Zenodo 최신 레코드(`api/records/19622962/files/...`)에서 받아야 한다 — 개념 DOI 페이지의 다운로드 링크는 HTML 오류 페이지를 준다. 남은 일: Stage 1을 후보 판별자로도 붙여 보기, 기본 Stage 2 교체 결정.
3. **SecretBench·FPSecretBench 신청을 서두를 것.** 저자 메일 → 데이터보호협약 서명 → GCP 계정이 필요해 리드타임이 길다.
4. **gitleaks 경계 조건 테스트 추가.** 하이픈으로 끝나는 크리덴셜 케이스가 우리 로더에도 있는지 확인.
