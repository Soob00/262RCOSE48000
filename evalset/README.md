# evalset/ — 실제 화면 평가셋 (데이터 담당)

실제 앱 화면에 **가짜 시크릿을 직접 붙여 넣고 캡처**한 스크린샷 + 정답 JSON. 발표에서 쓸 유일한 "실제 화면" 숫자가 여기서 나온다.
폴더 내용은 git에 올라가지 않는다(이 README만). 원본은 팀 비공개 드라이브에 둔다.

## 현재 평가셋 (2026-10-28) — 810장, 정답 시크릿 1,716개

| 폴더 | 장수 | 정답 | 만든 방법 | 상태 |
| --- | --- | --- | --- | --- |
| `evalset/` 바로 아래 (v1) | 144 | 298 | 실제 앱 창(터미널·IDE·브라우저) 캡처 + 직접 찍은 카톡 | dev 46 · test 98 (test는 여러 번 봄) |
| `v2/` | 380 | 919 | 실제 터미널·VS Code·Chrome 창 자동 캡처 | dev 207 · test 170 · 제외 3 |
| `v2b/` | 84 | 196 | 헤드리스 브라우저 (관리자 화면·채팅·에러 페이지) | test (여러 번 봄) |
| `v2c/` | 84 | 198 | 같은 방식, v3.6 완성 뒤 생성 | test (v3.6 독립 평가에 1회) |
| `v3auto/` | 65 | 67 | 오픈소스 문서·코드·설정의 비밀번호 예시 자리 + KDPII 실제 대화 | 코드·문서는 독립, 채팅은 v3.7 개발에 씀 |
| `v3chat/` | 53 | 38 | KDPII 실제 대화 + 값만 있는 말풍선, 시크릿 없는 대화 15장 | test (v3.7 독립 평가에 1회) |

- 값은 전부 `Fakes`가 만든 가짜. 넣은 값을 알기 때문에 정답 박스는 OCR 글자 좌표로 자동 생성한다(`python -m pixelclean.data.evalset_label`). `*.check.png`는 정답 박스를 그린 확인용 그림.
- 각 폴더의 `manifest.jsonl` = 화면 종류·조건·분할·넣은 값. v3auto·v3chat은 `subset`(cue/lone/neg)과 원문 출처(`source_path`)도 있다 — 다음 대화 평가셋은 이 대화들을 빼고 만든다.
- 받기: 팀 구글 드라이브의 압축본을 저장소의 `evalset/` 아래에 그대로 푼다(위 폴더 구조 유지).
- 돌리기(폴더 하나씩): `python -m pixelclean.eval.evalset --dir evalset/v2c --split test` (`--split all`이면 분할 무시). 묶음별·버전별 비교는 저장소 밖 `capstone/data/analysis/v3/`.
- 생성 도구(캡처·헤드리스 렌더·v3auto·v3chat)는 저장소 밖 `capstone/data/evalset_capture/`에 있다.
- 결과와 해석: [docs/REPORT_2026-10-28.md](../docs/REPORT_2026-10-28.md).

## 목표

- **100장 (최소 50장).** 100장이면 시크릿 약 300개 → 미탐 3%와 5%를 구분할 수 있다.
- 11월 초까지 50장, 11월 중순까지 100장.

## 만드는 법

1. 가짜 값 뽑기 — 실제 키는 절대 쓰지 않는다:
   ```
   .venv\Scripts\python -c "from pixelclean.data.synth.fakes import Fakes; f=Fakes(); print(f.github_pat()); print(f.password()); print(f.connection_string()); print(f.jwt())"
   ```
2. 실제 앱(터미널, VS Code, 브라우저 설정 화면, 슬랙/카톡, 에러 페이지, 개발자 도구)에 그 값을 붙여 넣고 **캡처**.
3. 파일명 `<종류>_<번호>.png` (예: `chat_012.png`). 같은 이름의 `.json`에 정답을 적는다(형식은 아래).
4. 정답 JSON은 프론트의 "라벨 JSON 내보내기" 버튼으로 만든다. 버튼이 아직 없으면 캡처하면서 표(파일명·타입·붙여 넣은 값·대략 위치)만 적어 두면 AI 담당이 JSON으로 바꿔 준다.

## 구성 (대략 비율)

| 화면 | 비율 | 넣을 것 |
| --- | --- | --- |
| 채팅·메신저 | 25% | 형식 없는 비밀번호("비번 X야"), `admin / pw`, 한국어 문장 |
| 터미널 | 20% | `.env` 출력, DB 접속 문자열, 줄바꿈된 긴 토큰 |
| IDE·설정 파일 | 20% | yaml/json/.env, PEM 개인 키 블록 |
| 브라우저 관리자 화면·표 | 15% | "Client Secret", "Access Token" 칸 |
| 개발자 도구·네트워크 | 10% | `Authorization: Bearer …`, 줄바꿈된 JWT |
| 로그·에러 페이지 | 10% | 로그 줄 안의 토큰 |

- **시크릿이 없는 화면도 15~20장** 넣는다(오탐 측정용). 대부분 화면에 커밋 해시·UUID·`YOUR_API_KEY` 같은 가짜 후보를 섞는다.
- 조건: 다크 테마 30% 이상, 줄바꿈된 값 20% 이상, 카톡·슬랙을 거쳐 재압축된 것 15% 이상, 일부가 가려진 것 몇 장.
- 정규식이 잘 잡는 AWS 키만 잔뜩 넣으면 의미 없다. "형식 없는 비밀번호·채팅·줄바꿈 토큰"처럼 **우리만 잡을 수 있는 것** 위주로.

## 정답 JSON 형식 (`docs/contracts.md` 6절)

```json
{
  "format": "pixelclean-annotation", "version": 1,
  "image": {"file": "chat_012.png", "width": 1920, "height": 1080},
  "screen_kind": "chat",
  "conditions": ["dark"],
  "annotator": "A",
  "boxes": [
    {"id": "b0", "span_id": "s0", "type": "password", "box": [x, y, w, h], "text": "붙여 넣은 가짜 값 그대로"}
  ]
}
```

- `screen_kind`: terminal / ide / devtools / error_page / chat / admin / other
- `conditions`: dark / wrapped(줄바꿈) / occluded(일부 가림) / recompressed(재압축)
- `type`: api_key / token / password / connection_string / private_key (이번 학기 5종). 개인정보가 있으면 phone / email 등으로 적되, 집계는 5종만 한다.
- 한 값이 여러 줄로 쪼개졌으면 박스는 줄마다, `span_id`는 같게.
- `text`는 붙여 넣은 가짜 값 그대로(OCR이 얼마나 틀리는지 재는 데 쓴다).

## 분담

- 데이터 담당이 주도, 백엔드·프론트가 각각 1/3씩 라벨.
- 20장은 두 사람이 따로 라벨해서 일치도를 잰다.
- AI 담당은 이 폴더를 **보지 않는다**(평가의 독립성). 평가 실행은 `python -m pixelclean.eval.evalset --dir evalset` (AI 담당이 만드는 중).
