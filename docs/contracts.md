# 파트 간 계약 (schema_version 1.3)

모델(AI-A·AI-B) · 백엔드 · 프론트엔드가 주고받는 것의 단일 기준 문서. 여기를 바꾸면 `schema_version`을 올린다.

## 0. 공통 원칙

- **무저장**: 이미지·OCR 텍스트·탐지된 문자열은 디스크·로그·응답 어디에도 남기지 않는다.
- **API는 텍스트를 내보내지 않는다**: 응답에는 박스만 있다. 문자 오프셋도 API 밖으로 나가지 않는다(Python 문자열 인덱스와 JS UTF-16 인덱스가 달라 사고가 난다).
- **좌표**: 원본 이미지 픽셀, `[x, y, w, h]`, 좌상단 원점, float, 이미지 경계로 클립.
- **택소노미는 `pixelclean/taxonomy.yaml` 한 곳**에서만 정의한다. Python은 직접 읽고, 프론트는 `GET /meta`로 받는다.
- 테스트·예제·평가셋의 시크릿과 개인정보는 전부 가짜 값.

## 1. 택소노미

`taxonomy.yaml`의 클래스 항목: `id`, `group`(secret|pii|aux), `tier`(primary|secondary|aux), `masked_by_default`, `label_ko`, `color`.

- `tier=primary` 10개가 주 KPI 대상, `secondary` 3개(name, address, employee_id)는 최선 노력, `aux` 2개는 마스킹하지 않는다.
- 클래스 순서 = Stage 1 라벨 인덱스. 가중치가 있는 상태에서는 순서를 바꾸지 않는다.

## 2. HTTP API (백엔드 ↔ 프론트엔드)

### `GET /meta`
```json
{
  "schema_version": "1.1",
  "model_version": "rules-only",
  "limits": {"max_upload_bytes": 15728640, "max_pixels": 40000000},
  "presets": ["strict", "balanced", "relaxed"], "default_preset": "balanced",
  "modes": ["rules", "rules+entropy", "rules+ai", "full"], "default_mode": "full",
  "feedback_enabled": false,
  "taxonomy": [{"id": "api_key", "group": "secret", "tier": "primary", "masked_by_default": true, "label_ko": "API 키", "color": "#f87171"}]
}
```
프론트는 시작할 때 한 번 받아 표시명·색·용량 상한에 쓴다. 받지 못하면 내장 기본값으로 동작하되 경고를 띄운다.

### `POST /detect` (multipart: `image`, `preset`, `mode`)
```json
{
  "schema_version": "1.3",
  "model_version": "rules-v3.13.1+stage2-…",
  "boxes": [
    {"id": "b0", "span_id": "s0", "type": "token", "confidence": 0.95, "box": [x, y, w, h],
     "source": "rule", "masked_by_default": true, "reason": null}
  ],
  "latency_ms": {"ocr": 0, "detect": 0, "total": 0},
  "image_size": [width, height],
  "review": [{"box": [x, y, w, h], "reason": "low_ocr_confidence"}]
}
```
- `review` (1.3): **가리지는 않았지만 사용자가 직접 확인해야 할 곳.** OCR이 흐리거나 작은 글씨를 자신 없게 읽은 줄이다(`pixelclean/review.py` —
  영숫자 6자 이상인 줄 중 OCR 신뢰도 < 0.80, 또는 줄 높이 ≤ 13px이고 < 0.93). 이런 화면에서는 탐지가 값을 놓칠 수 있다(rules-v3.13의 레드팀
  실사용 미탐 16건 중 14건이 이 영역 안 — 사후 수치). 빈 목록이면 알림 없음. **프론트는 영역을 가리지 말고 테두리로 표시하고
  "글자가 흐리거나 작아 시크릿을 놓쳤을 수 있습니다 — 이 부분을 직접 확인하세요"라고 안내한다.** 미탐 없는 화면에서 뜨는 비율은
  기존 평가셋 2%, 잡음 벤치마크 7%, 레드팀 11%였다. 1.2 클라이언트는 무시해도 동작이 같다.
- `span_id`: 줄바꿈으로 나뉜 한 스팬의 박스들은 같은 `span_id`를 갖는다. **프론트는 마스킹 켜기/끄기를 `span_id` 단위로 한다.**
- `source`: `rule | model | both`.
- 개인 키(`private_key`)는 줄 박스에 더해 줄 사이의 틈까지 덮는 영역 박스가 겹쳐서 온다(rules-v3.13 — OCR이 못 읽은 짧은 꼬리 줄을 덮는다).
  `span_id`가 채워지기 전까지 프론트는 서로 겹치는 `private_key` 박스를 한 덩어리로 켜고 끈다.
- `reason` (1.2, 선택): 박스의 근거. 룰북 v3.8.1.
  - `needs_review`: D3. 비밀번호 자리 값을 판별기가 확률만 보고 예시값·해시로 봤다. **가린 상태(`masked_by_default: true`)로 오고, 프론트는 확실한 박스와 다르게(점선·"확인 필요" 배지) 보여 준다.**
  - `share_link`: D4. 문서 공유 링크(Google Docs·Sheets·Slides·Forms·Drive). 타입은 `hash_or_id`(회색, 안 가림)이고, 프론트는 표시명을 "공유 링크"로 바꾼다.
  - `null`: 근거 표시 없음. 1.1 클라이언트는 이 필드를 무시해도 동작이 같다.
- 범위: 서버는 `PIXELCLEAN_SCOPE`(`mvp` 기본 = 개발 시크릿만, `all` = 개인정보 포함)에 따라 개인정보 박스를 낸다. `/health`의 `scope`로 확인한다.
- 에러: non-2xx + `{"detail": "..."}`. 413(용량·해상도), 400(디코드 실패), 422(파라미터), 504(분석 시간 초과), 500(분석 중 오류).
- 시간 제한: 분석(OCR·탐지)은 별도 작업 프로세스에서 돌고, `PIXELCLEAN_TIMEOUT_S`(기본 30초)를 넘기면 서버가 그 프로세스를 죽이고
  **504**를 낸 뒤 새로 띄운다. 다음 요청은 모델이 다시 올라올 때까지 3~5초 더 걸린다. 프론트는 504를 "분석이 너무 오래 걸립니다 —
  화면을 잘라서 다시 시도" 정도로 안내한다. 지금 값은 `/health`의 `timeout_s`(0 = 제한 없음, 서버 프로세스 안에서 실행).

### `POST /eval/batch` (multipart: `images[]`, `preset`, `mode`)
파일명별 `/detect` 결과와 지연 p50/p95. 평가 전용.

### `POST /feedback` (선택, 기본 꺼짐: `PIXELCLEAN_FEEDBACK=1`)
```json
{"schema_version": "1.1", "model_version": "…", "preset": "balanced", "mode": "full",
 "unmasked": {"hash_or_id": 2}, "manual_added": 1, "deleted": {"api_key": 1}}
```
타입별 **개수만** 받는다. 이미지·텍스트·좌표 필드는 스키마에 없고, 있으면 422. 사용자가 UI에서 옵트인했을 때만 보낸다.
`unmasked`/`deleted`는 오탐 신호, `manual_added`는 미탐 신호다.

### `GET /health`
`{"ok": true, "ocr": "...", "stage1": false, "model_version": "...", "scope": "mvp"}`

## 3. 프리셋 (AI-A 소유 → 백엔드)

`pixelclean/config/presets.yaml`이 유일한 출처. 코드에 임계값 숫자를 두지 않는다.
- `stage1_entity_threshold`: 문자별 `1 - P(O)`가 이 값 이상이면 후보.
- `stage2_genuine_threshold`: `P(genuine)`이 이 값 이상이면 마스킹 유지.
숫자는 5주차 미탐–오탐 곡선으로 확정한다(현재 값은 초안).

## 4. 판별 모듈과 모델 산출물 (AI-A → 백엔드)

- 진입점은 하나: `pixelclean.detect.pipeline.detect(blocks, mode, preset, stage1) -> list[Span]`. OCR·이미지에 의존하지 않는 순수 함수.
- 산출물 디렉터리 `models/`:
  - `manifest.json` — `model_version`, `taxonomy_version`, `taxonomy_sha256`, `stage1`(경로, tokenization: `char|subword`), `stage2`(경로), `trained_on`(데이터 버전), `git_commit`
  - 백엔드는 시작할 때 manifest의 `taxonomy_sha256`이 현재 `taxonomy.yaml`과 다르면 기동을 거부한다(라벨 인덱스 불일치 방지).
- 지연 예산(초안): OCR ≤ 1.2초, 탐지 전체 ≤ 0.3초, 합계 ≤ 2초.

## 5. 학습 데이터 포맷 (AI-B → AI-A)

JSONL, 한 줄 = 한 화면:
```json
{"kind": "terminal", "template_id": "terminal/3", "meta": {}, "blocks": [{"text": "line1\nline2", "spans": [[start, end, "type"]]}]}
```
- 블록 안 라인 경계는 `"\n"`. Stage 1 토크나이저에서만 `[NL]` 토큰이 된다.
- 오프셋은 Python 문자열 인덱스, `[start, end)`.
- **학습·검증 분할은 `template_id` 단위**로 한다(행 단위 분할 금지).
- 데이터셋 역할은 `pixelclean/data/loaders.ROLES`가 강제한다: KDPII·SPY·평가셋은 학습 용도로 열 수 없다.

## 6. 평가셋 주석 포맷 (전원 → AI-B)

이미지 1장 = `<이름>.png` + `<이름>.json`. 검수 UI의 "라벨 JSON 내보내기"가 이 포맷을 만든다.
```json
{
  "format": "pixelclean-annotation", "version": 1,
  "image": {"file": "term_012.png", "width": 1920, "height": 1080},
  "screen_kind": "terminal",
  "conditions": ["dark", "wrapped"],
  "annotator": "A",
  "boxes": [
    {"id": "b0", "span_id": "s0", "type": "token", "box": [x, y, w, h], "text": "<화면에 보이는 가짜 값 그대로>"}
  ]
}
```
- `screen_kind`: `terminal | ide | devtools | error_page | chat | admin | other`
- `conditions`: `dark`, `wrapped`(줄바꿈 분리), `occluded`(부분 가림), `recompressed`
- `text`: 주석자가 넣은 가짜 원문 값. "OCR 오류 시크릿 재현율"을 재는 데 필요하다. 평가셋은 가짜 값이므로 저장해도 된다.
- 규칙 상세는 `docs/RULEBOOK_v3.8.1.pdf`(무엇을 가리나)와 `docs/REDTEAM_GUIDE.md` 4절(박스 범위·타입).
- 평가셋은 git에 넣지 않는다(`/evalset/` ignore). 비공개 드라이브에 둔다.

## 7. 실험 기록

`runs.jsonl`(git ignore)에 평가 실행마다 한 줄: `time`, `git_commit`, `model_version`, `dataset`, `mode`, `preset`, `metrics`.
`eval.evalset`은 여기에 `dir`(평가 폴더), `labels_sha256`(라벨 JSON 해시), `scope`, `ocr`(엔진·인식 언어·캐시 사용 장수), `ocr_stats`, `latency`를 더 적는다.
발표 수치는 반드시 이 파일의 한 줄로 추적 가능해야 한다.

## 8. 로그 허용 목록 (백엔드)

`mode`, `preset`, 타입별 개수, 박스 수, 단계별 지연, `model_version`만. 그 밖의 값(파일명 포함)은 기록하지 않는다. `tests/test_server.py`가 강제한다.
