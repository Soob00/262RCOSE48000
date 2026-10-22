# 프론트 작업 요청서

작성: 2026-10-22 · 대상: 프론트 담당 · 같이 볼 것: [README.md](../README.md)(실행법), [contracts.md](contracts.md)(API 계약), [HANDOFF.md](HANDOFF.md)(현황)

## 지금 상태

- `web/`(React + Vite)에 **붙여넣기 → 박스 표시 → 켜고 끄기 → 단색 PNG 저장**까지 동작한다.
- 실행: 터미널 1 `.venv/Scripts/python -m uvicorn pixelclean.server.app:app --port 8000`, 터미널 2 `cd web` → `npm run dev` → http://localhost:5173
- 시연용 이미지: `demo/*.png` (전부 가짜 값).
- 백엔드 `POST /detect` 응답(이미지 → 박스 목록). 박스 하나:
  ```json
  {"id": "", "span_id": "", "type": "token", "confidence": 0.95, "box": [x, y, w, h],
   "source": "rule|model|both", "masked_by_default": true}
  ```
  `type`은 15개 중 하나. 시크릿 5종(`api_key`, `token`, `password`, `connection_string`, `private_key`)이 이번 학기 범위이고,
  개인정보(`phone`, `email`, …)와 보조(`placeholder`, `hash_or_id`)도 내려온다. `id`·`span_id`는 지금 빈 문자열인데 백엔드가 곧 채운다.

## 해 줄 것 — 이 순서대로

### 1. 라벨 JSON 내보내기 버튼 (가장 급함, 이번 주)

현재 화면의 박스들을 아래 형식으로 다운로드한다. **실제 화면 평가셋 100장이 이 버튼에 달려 있다.** 디자인보다 먼저.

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

- 박스마다 `type` 드롭다운 + `text` 입력칸(주석자가 직접 타이핑). 서버가 준 타입을 기본값으로.
- 화면 단위 입력: `screen_kind`(terminal / ide / devtools / error_page / chat / admin / other), `conditions`(dark / wrapped / occluded / recompressed, 다중 선택), `annotator`.
- 원본 파일명을 기억했다가 `image.file`에 넣는다(서버에는 보내지 않아도 됨).
- 최소 버전 = 내보내기만. 불러오기(JSON → 박스)는 그다음.
- 형식 상세: [contracts.md 6절](contracts.md).

### 2. 줄바꿈된 한 시크릿의 박스를 같이 켜고 끄기

긴 토큰은 줄마다 박스가 따로 온다. 백엔드가 `span_id`를 채우면, 같은 `span_id`인 박스는 하나처럼 토글·삭제. 목록에 "2줄" 같은 표시.

### 3. 용어·색·기본값을 서버에서 받기

`GET /meta`(백엔드 작업 중)에서 타입 목록·한글 라벨·색·프리셋·업로드 상한을 받아 `web/src/lib/boxes.ts`의 하드코딩을 대체. 실패하면 지금 값으로 폴백 + 경고 한 줄.

### 4. 유형별 필터와 공급자 표시

타입 체크박스로 "API 키만 보기 / 전체 끄기" 일괄 조작, "시크릿 5종만" 토글. 백엔드가 `rule_id`를 주면 "AWS", "GitHub" 같은 공급자 배지.

### 5. 작은 것

- 업로드 상한 25MB → 15MB(백엔드와 통일). `/meta`가 생기면 거기서 읽는다.
- `web/src/types.ts`의 `MODES`에 `rules+struct` 추가.

### 6. 그다음에 디자인

시연 화면은 깔끔할수록 좋다. 단, 아래 둘은 보안 때문에 바꾸면 안 된다(이미 그렇게 돼 있으니 유지):

- **마스킹은 단색 박스만.** 블러·모자이크 금지(복원 공격 대상).
- **내보내기는 새 캔버스에 재인코딩.** 원본 파일 바이트 재사용 금지(잘린 영역·메타데이터가 남는다).

## 하지 말 것

- 이미지나 OCR 텍스트를 서버·로컬에 저장하는 기능.
- 실제 API 키·비밀번호로 테스트. 가짜 값은 `python -c "from pixelclean.data.synth.fakes import Fakes; f=Fakes(); print(f.github_pat(), f.password())"`로 만든다.

## 맞출 것

백엔드 담당과 `span_id` · `/meta` · `rule_id` 필드 이름을 [contracts.md](contracts.md) 기준으로 맞춘다. 막히면 HANDOFF.md 2절(실행법)부터.
