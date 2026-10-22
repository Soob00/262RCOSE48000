# 프론트 작업 요청서 — 0에서 시작

작성: 2026-10-22 · 대상: 프론트 담당 · 같이 볼 것: [README.md](../README.md)(백엔드 실행법), [contracts.md](contracts.md)(API 계약)

프론트는 이 저장소에 없다. **백엔드 API만 보고 새로 만든다.** 프레임워크는 자유(React/Vue/Svelte, 번들러 자유). 백엔드와는 HTTP로만 통신한다.

## 1. 뭘 만드는 건가

"스크린샷을 붙여넣으면 2초 안에 API 키·비밀번호를 찾아 **단색 박스로 가린 PNG**를 내려주는" 로컬 웹 화면. 사용자는 개발자이고, 가릴 것을 **검수(켜고 끄고, 직접 추가)**한 뒤 저장한다.

흐름: 이미지 입력 → `/detect` 호출 → 박스 표시 → 검수 → 단색 박스로 그려서 PNG 저장/복사.

## 2. 백엔드 API (localhost:8000)

실행은 README. 개발 중 프록시는 `/api` → `http://localhost:8000`.

### `POST /detect` (multipart)

| 필드 | 값 |
| --- | --- |
| `image` | PNG/JPEG/WebP 파일. 15MB·40M 픽셀 초과면 413 |
| `preset` | `strict` / `balanced`(기본) / `relaxed` |
| `mode` | `full`(기본). 나머지는 실험용 |

응답:

```json
{
  "model_version": "rules-only",
  "boxes": [
    {"id": "", "span_id": "", "type": "token", "confidence": 0.95,
     "box": [x, y, w, h], "source": "rule", "masked_by_default": true}
  ],
  "latency_ms": {"ocr": 1800.0, "detect": 9.0, "total": 1810.0},
  "image_size": [w, h]
}
```

- `box`는 **원본 이미지 픽셀** 좌표. 화면에 축소해 보여 주면 비율을 곱해 그린다.
- `type` 15개. 그룹으로 묶어 색을 달리 한다:
  - 시크릿(이번 학기 범위, 빨강 계열): `api_key`, `token`, `password`, `connection_string`, `private_key`
  - 개인정보(확장, 파랑 계열): `phone`, `email`, `name`, `address`, `rrn`, `account`, `card`, `employee_id`
  - 보조(회색 점선, 기본 안 가림): `placeholder`, `hash_or_id`
- `masked_by_default`가 초기 체크 상태. 사용자는 바꿀 수 있다.
- `id`·`span_id`는 지금 빈 문자열. 백엔드가 채우면: **같은 `span_id` = 한 시크릿이 여러 줄로 쪼개진 것** → 하나처럼 켜고 끈다. 그 전까지는 박스마다 프론트가 id를 붙인다.
- 한글 라벨·색은 일단 프론트에 하드코딩. 백엔드가 `GET /meta`를 만들면 거기서 받도록 바꾼다(타입 목록·라벨·색·프리셋·상한).

### `GET /health` → `{"ok": true, "ocr": "...", "stage1": false}`

## 3. 화면 기능 — 이 순서대로

1. **입력**: 붙여넣기(Ctrl+V), 드래그 앤 드롭, 파일 선택. PNG/JPEG/WebP, 15MB 이하.
2. **박스 표시**: 이미지 위에 타입별 색 테두리 + 라벨(한글) + 신뢰도. 오른쪽에 박스 목록(체크박스 = 가림 여부).
3. **검수**: 클릭으로 켜고 끄기, 박스 삭제, 빈 곳 드래그로 박스 추가, 이동·크기 조절. "전부 가리기 / 전부 해제 / 기본값으로".
4. **내보내기**: 켜진 박스를 **단색**으로 채운 PNG 다운로드 + 클립보드 복사. 단색 색은 몇 가지 중 선택.
5. 프리셋 선택(strict/balanced/relaxed)하면 다시 `/detect`. 사용자가 직접 추가한 박스는 유지.
6. 지연 표시: `latency_ms`와 브라우저 왕복 시간.
7. 디자인.
8. (나중에, 시간 되면) **라벨 JSON 내보내기** — 형식은 4절. 평가셋 정답은 당분간 스프레드시트 → JSON 변환 스크립트(AI 담당)로 만든다.

## 4. 라벨 JSON (나중에)

실제 화면 평가셋의 정답 형식이다. 당장은 필요 없고, 시간이 되면 "라벨 JSON 내보내기" 버튼이 아래 형식을 다운로드하게 한다. 상세는 [contracts.md 6절](contracts.md).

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

- 박스마다 `type` 드롭다운 + `text` 입력칸(주석자가 타이핑). 서버가 준 타입이 기본값.
- 화면 단위: `screen_kind`(terminal / ide / devtools / error_page / chat / admin / other), `conditions`(dark / wrapped / occluded / recompressed, 다중), `annotator`.
- 원본 파일명을 기억해 `image.file`에 넣는다(서버에 안 보내도 됨).
- 여러 박스를 선택해 "같은 스팬"으로 묶으면 같은 `span_id`.
- 최소 버전 = 내보내기만. 불러오기는 그다음.

## 5. 반드시 지킬 것 (보안)

- **마스킹은 단색 박스만.** 블러·모자이크·픽셀화 금지 — 복원 공격 대상이다.
- **내보내기는 새 캔버스에 다시 그려서 인코딩.** 원본 파일 바이트를 재사용하면 잘린 영역·메타데이터가 남는다(aCropalypse).
- 이미지·OCR 텍스트를 서버나 로컬 저장소에 남기는 기능을 만들지 않는다. 라벨 JSON은 가짜 값만 담으므로 저장해도 된다.
- 실제 API 키·비밀번호로 테스트하지 않는다. 가짜 값: `python -c "from pixelclean.data.synth.fakes import Fakes; f=Fakes(); print(f.github_pat(), f.password())"`. 시연 이미지는 `demo/*.png`.

## 6. 확인·질문

- 필드 이름(`span_id`, `/meta`, `rule_id`)은 백엔드 담당과 [contracts.md](contracts.md) 기준으로 맞춘다.
- 막히면 README(실행법) → HANDOFF.md 2절.
