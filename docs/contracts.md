# 파트 간 계약 (schema_version 1.4)

모델(AI-A·AI-B) · 백엔드 · 프론트엔드가 주고받는 것의 단일 기준 문서. 여기를 바꾸면 `schema_version`을 올린다.

## 0. 공통 원칙

- **무저장**: 이미지·OCR 텍스트·탐지된 문자열은 디스크·로그·응답 어디에도 남기지 않는다.
- **API는 텍스트를 내보내지 않는다**: 응답에는 박스만 있다. 문자 오프셋도 API 밖으로 나가지 않는다(Python 문자열 인덱스와 JS UTF-16 인덱스가 달라 사고가 난다).
- **좌표**: 브라우저가 디코드한 그림(EXIF 방향 적용 — 2절 좌표계)의 픽셀, `[x, y, w, h]`, 좌상단 원점, float, 이미지 경계로 클립.
- **택소노미는 `pixelclean/taxonomy.yaml` 한 곳**에서만 정의한다. Python은 직접 읽고, 프론트는 `GET /meta`로 받는다.
- 테스트·예제·평가셋의 시크릿과 개인정보는 전부 가짜 값.

## 1. 택소노미

`taxonomy.yaml`의 클래스 항목: `id`, `group`(secret|pii|aux), `tier`(primary|secondary|aux), `masked_by_default`, `label_ko`, `color`.

- `tier=primary` 10개가 주 KPI 대상, `secondary` 3개(name, address, employee_id)는 최선 노력, `aux` 2개는 마스킹하지 않는다.
- 클래스 순서 = Stage 1 라벨 인덱스. 가중치가 있는 상태에서는 순서를 바꾸지 않는다.

## 2. HTTP API (백엔드 ↔ 프론트엔드)

서버는 이 컴퓨터에서만 받는 로컬 프로세스다. 실행은 `python -m pixelclean.server`(127.0.0.1:8000, 접속 기록 끔 — README).
리버스 프록시(nginx 등)나 포트 전달 뒤에 두지 않는다. 프록시 머리말(`X-Forwarded-For` 등)을 붙이는 프록시는 아래 403 규칙에 걸리지만,
머리말 없이 넘기는 전달(nginx 기본 `proxy_pass`, `ssh -L`, socat)은 이 컴퓨터에서 온 연결로 보여 서버가 가려낼 수 없다 — 그런
설정으로 다른 기기에 열면 Origin이 없는 요청(curl·스크립트)은 그대로 분석된다.

- **경로 (1.4)**: 모든 API를 `/x`와 `/api/x` 둘 다로 받는다. 개발 중 Vite 프록시가 `/api`를 떼고 넘기는 것과 같은 규칙이라, 빌드된 화면을
  이 서버가 `/`에서 내줄 때도 프론트 코드(`/api/detect`)가 그대로 돈다. 화면 폴더는 `frontend/dist`(다른 곳이면 `PIXELCLEAN_WEB_DIR`).
- **이 컴퓨터 밖 요청은 403 (1.4)**: 연결한 쪽 주소가 이 컴퓨터(루프백)가 아니거나, `Host`가 `localhost`·`127.0.0.1`·`[::1]`이 아니거나
  (DNS 리바인딩), `Origin`이 이 컴퓨터의 페이지(`localhost`·`127.0.0.1`·`[::1]`의 `http`·`https` 출처, 포트는 무엇이든)가 아니면
  본문을 읽기 전에 막는다. 다른 사이트의 폼 전송은 CORS 사전 확인 없이 오고 CORS는 응답만 숨기기 때문이다. `Origin: null`(샌드박스 iframe·
  file://)과 웹소켓 핸드셰이크, CORS 사전 확인(`OPTIONS`)도 같은 검사를 먼저 거친다(사전 확인도 막히면 403 JSON). `Host`나 `Origin`이
  둘 이상인 요청과, ASCII가 아니거나 1KB보다 긴 `Host`·`Origin`도 403이다(브라우저는 하나씩, 국제 도메인도 punycode로 보낸다). Host·Origin은
  브라우저만 막는다(다른 기기의 curl은 아무 값이나 보낸다) — 그래서 연결한 쪽 주소도 본다(`Host`가 없는 요청은 연결한 쪽 주소로만
  가린다 — 브라우저는 늘 보낸다). 프록시 머리말(`X-Forwarded-For`·`Forwarded`·`X-Real-IP`)이 붙은 요청도 막는다: 원래 보낸 쪽을 알 수 없고,
  uvicorn이 `X-Forwarded-For`로 연결한 쪽 주소를 바꿔 쓴다(`FORWARDED_ALLOW_IPS='*'`면 다른 기기가 `127.0.0.1`이라고 적기만 해도
  넘었다). 브라우저와 Vite 개발 프록시(기본 설정)는 이 머리말을 붙이지 않는다 — `vite.config.ts`의 프록시에 `xfwd: true`를 켜면 403이다.
  실행기는 uvicorn의 프록시 머리말 처리도 끈다. 다른 기기에서 쓰려면 `PIXELCLEAN_ALLOWED_HOSTS`(이름이나 IP만 — 포트·스킴 없이,
  예: `192.168.0.10`)와 `PIXELCLEAN_CORS`(출처를 하나씩 — 예: `http://192.168.0.10:8000`. `*`는 아무 출처도 열지 않는다 — 1.3까지는
  모든 출처를 열었다)를 정한다(둘 다 쉼표 구분. 적힌 값과 받은 값을 둘 다 브라우저가 쓰는 꼴로 맞춰 비교한다 — 대소문자, 기본 포트 `:80`·`:443`, IPv6를 줄여
  쓴 꼴, 한글 같은 국제 도메인 이름(Chrome과 같은 UTS 46 punycode — `_`·기호가 든 이름도)을 가리지 않는다. 경로가 붙은 값은 출처가 아니다). `PIXELCLEAN_ALLOWED_HOSTS`를 정하면 연결한 쪽 주소와 프록시 머리말은 보지
  않으므로, 그 네트워크의 누구나 인증 없이 분석을 시킬 수 있다(Docker 포트 연결도 이 값이 필요하다).
- **에러**: non-2xx + `{"detail": "<한글 문장>"}`. 422만 `detail`이 `[{"loc", "msg", "type"}]` 목록이다(받은 값은 되돌려 주지 않는다).

| 코드 | 언제 |
| --- | --- |
| 400 | 이미지를 읽을 수 없다(PNG·JPEG·WebP가 아니거나 깨짐). 받지 않는 PNG(16비트 색 + tRNS 투명색, 애니메이션 밖에 기본 그림이 따로 있는 APNG — 둘 다 스크린샷 도구가 쓰지 않는다. `detail`이 다르다). `/eval/batch`의 파일 이름 중복 |
| 403 | 이 컴퓨터 밖에서 온 요청(위) |
| 404·405 | 없는 경로, 맞지 않는 메서드. 빌드된 화면을 내줄 때는 API 라우트에 맞지 않는 요청을 화면 쪽이 받아 `GET`은 404(`GET /detect`도 — 화면이 없으면 405), 그 밖의 메서드는 405다(없는 경로의 `POST`도 — 화면이 없으면 404). API 경로 끝에는 `/`를 붙이지 않는다(화면이 없으면 307로 `/`와 `/api`를 뗀 경로를 알려 주고, 화면이 있으면 위 규칙대로 404·405) |
| 408 | 요청 본문을 120초 안에 다 받지 못했다(멈춘 업로드). 답한 뒤 연결을 닫는다 — 다시 보내면 된다 |
| 413 | 용량(파일 15MB) 또는 해상도(4천만 픽셀). 요청 본문이 상한을 넘으면 다 받기 전에, 넘는 순간 413으로 답한다(나머지 본문은 서버가 받아서 버린다 — 연결을 끊으면 브라우저가 413 대신 연결 오류를 봤다) |
| 422 | 파라미터(`preset`·`mode` 값, 필드 누락) |
| 499 | 차례를 기다리는 사이 요청한 쪽이 연결을 끊었다 — 분석은 돌리지 않았다(받는 쪽이 없다) |
| 500 | 분석 중 오류 |
| 504 | 분석 시간 초과(`PIXELCLEAN_TIMEOUT_S` — 아래 시간 제한. `/eval/batch`는 그 파일만 `errors`에 담는다) |

### `GET /meta` (1.4)
```json
{
  "schema_version": "1.4",
  "model_version": "rules-v3.13.1+stage2-…",
  "scope": "mvp",
  "types": ["api_key", "token", "password", "connection_string", "private_key", "placeholder", "hash_or_id"],
  "formats": ["image/png", "image/jpeg", "image/webp"],
  "limits": {"max_upload_bytes": 15728640, "max_pixels": 40000000},
  "presets": ["strict", "balanced", "relaxed"], "default_preset": "balanced",
  "modes": ["rules", "rules+entropy", "rules+struct", "rules+ai", "full"], "default_mode": "full",
  "feedback_enabled": false,
  "taxonomy": [{"id": "api_key", "group": "secret", "tier": "primary", "masked_by_default": true, "label_ko": "API 키", "color": "#f87171"}]
}
```
- 프론트는 시작할 때 한 번 받아 표시명·색·용량 상한·프리셋 목록에 쓴다. 받지 못하면 내장 기본값으로 동작하되 경고를 띄운다.
- 전부 단일 출처에서 만든다: `taxonomy` = `taxonomy.yaml` 그대로, `presets`·`default_preset` = `presets.yaml`, `limits` = 서버 상한.
- `types`: 지금 범위(`scope`)에서 서버가 낼 수 있는 박스 타입(taxonomy 순서). `mvp`(기본)면 개인정보 타입이 빠진다 — 프론트는 여기 없는
  타입의 선택지(예: "찾을 항목"의 이메일·전화번호)를 감춘다.
- 박스마다 오는 `masked_by_default`가 기준이다. 프론트가 모르는 타입이 오면 가린 상태로 둔다(1.4, 프론트 반영 전 — 지금 화면은 자기 타입 표로
  정하고 모르는 타입을 보조 항목으로 둔다).
- `feedback_enabled`는 `POST /feedback`이 생기기 전까지 항상 `false`.

### `POST /detect` (multipart: `image`, `preset`, `mode`)
```json
{
  "schema_version": "1.4",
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
- `image`: PNG·JPEG·WebP만(1.4 — 다른 형식은 400). `preset` 기본값은 `presets.yaml`의 `default`, `mode` 기본값은 `full`.
- **좌표계 (1.4)**: 브라우저가 디코드한 그림의 픽셀 기준이다 — `createImageBitmap(파일)`의 그림·크기와 같다(프론트가 칠해 내보내는 그림).
  JPEG·PNG의 EXIF 방향은 Chrome처럼 적용한 뒤 분석한다(`image_size`도 돌린 뒤 크기): JPEG는 픽셀 데이터 앞에서 `Exif\0`으로 시작하고
  7바이트 이상인 첫 APP1 하나(표지는 libjpeg처럼 찾는다 — 표지 사이의 군더더기·FF00은 건너뛰고, 길이가 2보다 작은 표지는 내용이 없다),
  PNG는 픽셀 데이터 앞의 첫 eXIf(TIFF로 바로 시작할 때만), 그 안에서 SHORT 하나이고 1~8인 첫 방향 항목 — IFD0을 차례로 보며 첫 Exif IFD
  포인터는 그 자리에서 한 단계 들어가 본다(Pillow의 Exif API가 방향을 거기 쓴다). WebP의 EXIF·XMP
  방향과 픽셀 데이터 뒤에 붙은 PNG eXIf는 무시한다(Chrome 158 실측, `server/decode.py`). 투명 배경은 보이는 내용과 대비가 나는 단색 위에
  합성해 읽는다. 프론트는 `image_size`가 디코드한 그림 크기(`createImageBitmap`의 `width`·`height`)와 다르면 박스를 그리지 말고 알린다(1.4,
  프론트 반영 전). `<img>`의 `naturalWidth`와 비교하지 않는다 — Chrome은 해상도 정보(EXIF 144dpi 등)가 있는 JPEG의 natural 크기를 줄여
  보고해서, 맞는 박스를 거절하거나 미리보기에 박스를 2배로 그린다.
- `id` (1.4부터 채움): 응답 안에서 박스마다 `b0`, `b1`, … (응답 순서).
- `span_id` (1.4부터 채움): 한 값에서 나온 박스는 같은 `s<n>`이다. **프론트는 마스킹 켜기/끄기를 `span_id` 단위로 한다.** 같은 `span_id`로
  묶이는 것: 줄바꿈으로 나뉜 한 스팬의 줄 박스들, 서로 겹치는 개인 키(`private_key`) 박스 전부(아래 영역 박스, 블록이 나뉜 PEM 포함).
  그래서 개인 키 하나는 박스가 여럿이어도 한 덩어리로 켜고 끈다.
- `source`: `rule | model | both`.
- 개인 키(`private_key`)는 줄 박스에 더해 줄 사이의 틈까지 덮는 영역 박스가 겹쳐서 온다(rules-v3.13 — OCR이 못 읽은 짧은 꼬리 줄을 덮는다).
  영역 박스는 응답 끝쪽에 오고 같은 `span_id`의 줄 박스를 덮는다. 그래서 한 `span_id`의 박스 수는 줄 수가 아니고, 박스마다 라벨을 그리면
  뒤 박스의 칠이 앞 박스의 라벨을 덮는다 — 라벨은 칠을 다 한 뒤 `span_id`마다 한 번 그린다.
- `reason` (1.2, 선택): 박스의 근거. 룰북 v3.8.1.
  - `needs_review`: D3. 비밀번호 자리 값을 판별기가 확률만 보고 예시값·해시로 봤다. **가린 상태(`masked_by_default: true`)로 오고, 프론트는 확실한 박스와 다르게(점선·"확인 필요" 배지) 보여 준다.**
  - `share_link`: D4. 문서 공유 링크(Google Docs·Sheets·Slides·Forms·Drive). 타입은 `hash_or_id`(회색, 안 가림)이고, 프론트는 표시명을 "공유 링크"로 바꾼다.
  - `null`: 근거 표시 없음. 1.1 클라이언트는 이 필드를 무시해도 동작이 같다.
- 범위: 서버는 `PIXELCLEAN_SCOPE`(`mvp` 기본 = 개발 시크릿만, `all` = 개인정보 포함)에 따라 개인정보 박스를 낸다. `/meta`의 `scope`·`types`로 확인한다.
- 시간 제한: 분석(OCR·탐지)은 별도 작업 프로세스에서 돌고, `PIXELCLEAN_TIMEOUT_S`(기본 30초)를 넘기면 서버가 그 프로세스를 죽이고
  **504**를 낸 뒤 새로 띄운다. 다음 요청은 모델이 다시 올라올 때까지 3~5초 더 걸린다. 504의 `detail`에 "화면을 잘라서 다시 시도해 주세요"가
  들어 있다(1.4) — 프론트는 그대로 보여 주면 된다. 지금 값은 `/health`의 `timeout_s`(0 = 제한 없음, 서버 프로세스 안에서 실행).
- 대기열: 분석은 한 번에 한 건이다. 차례를 기다리는 사이 연결이 끊긴 요청은 돌리지 않는다(1.4, 이미 돌고 있는 분석은 끝까지 간다).
  프론트가 같은 화면을 다시 요청할 때 앞 요청을 `AbortController`로 끊으면 줄이 빨리 빈다. 시간 제한을 끈 모드(`timeout_s: 0`)에는
  대기열이 없다 — 요청마다 서버 프로세스의 스레드에서 따로(동시에 여러 건) 돌고, 끊긴 요청도 끝까지 돌린다(499 없음).
- 서버를 끌 때: Ctrl+C 한 번이면 새 연결을 받지 않고, 돌던 분석과 줄 선 요청을 마저 처리한 뒤 끝난다. 실행기(`python -m pixelclean.server`)로
  띄웠으면 그 사이 작업 프로세스가 시간 초과·죽음으로 사라져도 새로 띄우지 않는다 — 그 요청은 504·500, 남은 줄은 500이다(uvicorn 명령으로
  띄웠으면 새로 띄워 마저 처리한다). 두 번째 Ctrl+C(강제 종료)는 기다리지 않는다 — 실행기로 띄웠으면 돌던 분석과 줄 선 요청을 버리고(500),
  1초 뒤에도 열린 연결(올리다 멈춘 업로드, 응답을 읽지 않는 쪽)은 끊고 끝난다. uvicorn 명령으로 띄웠으면 uvloop이 있는 macOS·Linux는 연결을
  기다리지 않고 끝나지만, Windows(uvloop이 없다 — asyncio 루프, 파이썬 3.12 이상)는 강제 종료여도 열린 연결이 다 닫히기를 기다린다 — 돌던
  분석과 줄 선 요청이 다 끝나야, 멈춘 업로드가 있으면 본문 제한 시간(120초)까지, 응답을 읽지 않는 쪽이 있으면 끝없이. Windows에서는 실행기로
  띄운다. 종료 신호(SIGTERM)가 프로세스 묶음 전체에 가면(systemd 기본 설정, `kill -TERM -<묶음 번호>`) 작업 프로세스도 바로 끝나 돌던 분석은
  500이다 — 작업 프로세스가 SIGTERM을 무시하면 파이썬이 끝날 때 그 프로세스를 기다리다 멈춘다.

### `POST /eval/batch` (multipart: `images` 여러 개, `preset`, `mode`)
평가 전용. 파일마다 같은 필드 이름 `images`로 붙인다(`images[]`가 아니다).
```json
{"mode": "full", "preset": "balanced",
 "results": {"a.png": {"schema_version": "1.4", "boxes": [], "…": "POST /detect 응답"}},
 "errors": {"bad.png": {"status": 400, "detail": "이미지를 읽을 수 없습니다 (PNG·JPEG·WebP만 받습니다)"}},
 "latency_ms": {"p50": 0.0, "p95": 0.0}}
```
- 결과를 파일 이름으로 돌려주므로 이름이 겹치면 400. 파일 하나가 실패하면(읽지 못함 400·용량 413·분석 오류 500·시간 초과 504)
  배치 전체를 실패시키지 않고 그 파일만 `errors`에 담는다(지연 통계에서 빠진다, 1.4). 시간 제한은 파일마다 `POST /detect`와 같고,
  대기 중 취소(499)는 보지 않는다.
- 요청 하나의 본문은 64MB까지(넘으면 413) — 나눠 보낸다.

### `POST /feedback` — 계획만, 아직 구현되지 않았다 (만들지 지울지 팀 결정 대기)
켜는 방법(안): `PIXELCLEAN_FEEDBACK=1`. 생기기 전까지 `/meta`의 `feedback_enabled`는 `false`다.
```json
{"schema_version": "1.1", "model_version": "…", "preset": "balanced", "mode": "full",
 "unmasked": {"hash_or_id": 2}, "manual_added": 1, "deleted": {"api_key": 1}}
```
타입별 **개수만** 받는다. 이미지·텍스트·좌표 필드는 스키마에 없고, 있으면 422. 사용자가 UI에서 옵트인했을 때만 보낸다.
`unmasked`/`deleted`는 오탐 신호, `manual_added`는 미탐 신호다.

### `GET /health`
`{"ok": true, "ocr": "rapidocr[korean-PP-OCRv5-mobile]", "stage1": false, "model_version": "...", "scope": "mvp", "timeout_s": 30.0, "restarts": 0}`
- `ocr`: OCR 엔진과 인식 모델 이름(표시용 — 값으로 분기하지 않는다).
- `ok`: 분석을 받을 수 있는가 — 작업 프로세스가 살아 있다(모델을 올리는 중 포함). 쉬는 동안 죽었으면 `false`이고 다음 `/detect`가 새로 띄운다.
- `restarts` (1.4): 작업 프로세스를 새로 띄운 횟수(시간 초과·죽음). 시간 제한을 끈 모드(`timeout_s: 0`)에는 없다.
- 앞 분석이 길어도 바로 답한다(분석 대기열을 거치지 않는다).

### 버전 기록
- 1.4 (2026-12-03): `id`·`span_id` 채움, `GET /meta`, `/api/x` 경로, 403(이 컴퓨터 밖 요청 — 연결한 쪽 주소·Host·Origin), 받는 형식 PNG·JPEG·WebP, EXIF 방향·투명 배경 처리,
  413(본문 상한·Pillow 해상도 상한), 422 `detail`에서 받은 값 제거, 504 안내 문구, 499(대기 중 취소), `/eval/batch`의 `errors`·이름 중복 400,
  `/health`의 `restarts`. 2026-12-04 보강: 프록시 머리말이 붙은 요청 403, 멈춘 업로드 408, 받지 않는 PNG 400, 끝에 `/`가 붙은 경로도
  같은 본문 상한. 같은 날 보강 2: CORS 사전 확인도 403 검사를 먼저 거친다, 어느 EXIF를 보는지 Chrome과 맞춤(JPEG의 첫 `Exif\0` APP1,
  머리 없는 PNG eXIf, 첫 유효 방향 항목), 좌표계 기준을 `createImageBitmap` 크기로 적음, 서버를 끌 때의 동작을 적음,
  `--log-level debug`·`trace`에서도 요청 주소·경로를 남기지 않음. 2026-12-05 보강 3: Exif IFD에 쓴 방향·libjpeg식 표지 찾기·6바이트
  이하 `Exif\0` APP1 건너뛰기를 Chrome과 맞춤, 실행기의 강제 종료가 Windows에서도 바로 끝남, `PIXELCLEAN_CORS` 대소문자 무시,
  화면 경로 오류는 404, Pillow의 깨진 EXIF 경고를 끔. 2026-12-07 보강 4: `PIXELCLEAN_ALLOWED_HOSTS`·`PIXELCLEAN_CORS`를 받은 값까지
  브라우저 꼴로 맞춰 비교(대소문자·기본 포트·IPv6·국제 도메인 — 보강 3은 적힌 값만 소문자로 맞춰, 적힌 대로 보낸 Origin과 그 사전
  확인이 막혔다), `Host`·`Origin`이 둘 이상이거나 ASCII가 아니거나 1KB보다 길면 403(머리말을 수십만 줄 붙인 요청 하나가 서버를 수 초씩
  세웠다), 실행기의 강제 종료가 1초 뒤 남은 연결도 끊음, 실행기가 `--port 0`으로 LAN 주소에 묶으면 포트를 정하라고 알림. 같은 날 문서만 보강: `PIXELCLEAN_CORS`의 `*`는 아무 출처도 열지 않는다
  (1.3까지는 모든 출처를 열었다), `PIXELCLEAN_ALLOWED_HOSTS`에는 포트 없이 적는다, 이 컴퓨터의 `https` 출처도 받는다, `Host`가 없는 요청은 연결한
  쪽 주소로만 가린다, 시간 제한을 끈
  모드에는 대기열·499가 없다, `/eval/batch`는 파일별 504·500도 `errors`에 담는다, 경로 오류(404·405·307)를 표에 적음, 0절의 좌표
  문구를 2절 좌표계에 맞춤.
- 1.3 (2026-12-01): `review`(확인 알림 영역).
- 1.2: 박스의 `reason`.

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

서버 로그(`pixelclean` 로거)는 아래 항목만 `key=value`로 남긴다. 이미지·OCR 글자·탐지된 값·좌표·파일명·요청 주소·`Host`/`Origin` 값은
남기지 않는다. `tests/test_server.py`가 로그의 key가 이 목록 안에 있는지, 가짜 값과 파일명이 어느 로그에도 없는지 확인한다.

| 언제 | 항목 |
| --- | --- |
| 기동 | `ocr`(엔진 이름), `stage1`(사용 여부), `model_version`, `scope`, `timeout_s` |
| 요청 한 건 | `mode`, `preset`, `types`(타입별 개수), `n`(박스 수), `review`(확인 알림 영역 수), `ocr_ms`, `detect_ms`, `total_ms` |
| 시간 초과(504) | `limit_s` |
| 본문 수신 시간 초과(408) | `limit_s` — 받은 크기·내용은 남기지 않는다 |
| 분석 오류(500) | `kind` — 예외 종류와 마지막 코드 위치(`ValueError rules.py:120`). 예외 메시지는 OCR 글자가 섞일 수 있어 남기지 않는다 |
| 차단(403) | `reason`(`client`·`host`·`origin`) — 값(주소·Host·Origin)은 남기지 않는다. 프록시 머리말로 막으면 `client` |
| 취소(499) | 항목 없음 |
| 강제 종료 뒤 남은 연결을 끊음(실행기) | `n`(끊은 연결 수) |

- 모델 로드 실패는 작업 프로세스가 traceback 전체를 stderr에 찍는다 — 사용자 입력이 없는 단계다. 기동 중에 Ctrl+C·종료 신호로 멈추면
  uvicorn이 기동 실패 traceback(`WorkerCrashed: stopped`)을 찍는다 — 코드 위치뿐이다. 작업 프로세스가 막 뜨는 순간(신호 처리를 걸기 전)에
  Ctrl+C가 오면 작업 프로세스도 `KeyboardInterrupt` traceback을 찍을 수 있다 — 역시 코드 위치뿐이다.
- 분석 중 예외는 작업 프로세스도 콘솔에 찍지 않는다(예외 메시지에 입력 글자가 섞인다) — 부모에 `kind`만 보낸다.
- uvicorn의 접속 기록(access log)은 클라이언트 주소와 요청 줄을 남기므로 끈다 — 앱이 import될 때 `uvicorn.access` 로거에 모두 버리는
  거르개를 건다. uvicorn의 로깅 설정은 로거를 다시 켜도 거르개는 지우지 않으므로 어떻게 띄우든(uvicorn 명령, `uvicorn.run()`, IDE,
  `--lifespan off`) 꺼진다. 실행 옵션(`--no-access-log`)도 그대로 붙인다.
- 웹소켓도 끈다. 이 앱에는 웹소켓이 없는데, 켜 두면 다른 사이트가 연 핸드셰이크를 막아도 uvicorn이 `uvicorn.error`에 주소·경로·쿼리째
  남겼다. 앱이 import될 때 `uvicorn.error`에 그 줄(`"WebSocket <경로>"`)을 버리는 거르개를 건다(아래 DEBUG·TRACE 줄도) — 웹소켓을 켠
  채 띄워도 남지 않는다.
  그래도 `python -m pixelclean.server`는 기본으로 끄고(`ws="none"`), uvicorn을 직접 띄울 때는 `--ws none`을 붙인다. 끈 채 핸드셰이크가
  오면 uvicorn이 `Unsupported upgrade request.`·`No supported WebSocket library detected` 경고를 남긴다 — 일부러 끈 것이라 설치 문제가
  아니고, 요청 경로·주소는 남지 않는다(요청은 일반 HTTP로 처리돼 403).
- `--log-level debug`·`trace`로 띄워도 uvicorn의 DEBUG·TRACE 줄은 남지 않는다. 웹소켓 라이브러리가 핸드셰이크 요청 줄과 머리말(Cookie
  포함)을, uvicorn이 연결마다 주소를, `uvicorn.asgi`가 요청마다 주소·경로·쿼리를 찍기 때문이다 — 앱이 `uvicorn.error`의 INFO 미만 줄과
  `uvicorn.asgi` 전체를 버린다. uvicorn 자체를 디버깅할 때는 이 거르개(`server/app.py`의 `_quiet_uvicorn`)를 잠시 뗀다.
- Pillow의 DEBUG 로그(EXIF 값을 그대로 찍는다), 해상도 경고(픽셀 수), 깨진 EXIF 경고(`Corrupt EXIF data…`·`Truncated File Read` —
  바이트 수·태그 번호)는 서버가 끈다(`server/decode.py`).
- 빌드된 화면을 내주는 경로에서 파일 이름이 될 수 없는 경로(Windows의 `<>:"|?*`, 널 바이트)는 404다 — 예전에는 Windows에서 500이었고
  uvicorn이 요청 경로(다른 사이트의 `<img>`도 정할 수 있다)와 화면 폴더의 절대 경로(사용자 이름)를 traceback째 남겼다(`server/app.py`의
  `_WebFiles`).
