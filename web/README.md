# 픽셀클린 (PixelClean) — 웹 프론트엔드

스크린샷을 붙여넣으면 백엔드가 시크릿·개인정보 위치를 박스로 돌려주고, 사용자가 검토한 뒤 **불투명 단색 박스**로 마스킹한 PNG를 내보내는 도구입니다.

스택: Vite + React + TypeScript (UI/캔버스/상태 라이브러리 없음, 단위 테스트용 vitest만 추가)

## 실행

```bash
npm install
npm run dev        # http://localhost:5173
```

- 개발 서버는 `/api/*` 요청을 `http://127.0.0.1:8000` 으로 프록시하며 `/api` 접두사를 제거합니다. (백엔드는 `POST /detect` 로 수신)
- 백엔드를 먼저 실행해 두세요. 연결되지 않으면 화면 우측에 오류 상태가 표시됩니다.
- API 기본 경로는 환경변수 `VITE_API_BASE` 로 바꿀 수 있습니다. (기본값 `/api`, `.env.example` 참고)

```bash
npm run build      # 타입 검사 + 프로덕션 빌드 (dist/)
npx tsc --noEmit   # 타입 검사만
npm test           # 좌표 변환·응답 파싱 단위 테스트 (vitest)
```

## 사용법

1. 페이지 어디서든 `Ctrl+V` 로 스크린샷 붙여넣기 / 드래그 앤 드롭 / `파일 열기` (PNG·JPEG·WebP)
2. 자동 탐지 결과가 박스로 표시됩니다. 처리 시간(OCR / 탐지 / 서버 합계)과 브라우저에서 측정한 왕복 시간이 함께 표시됩니다.
3. 검토
   - 박스 클릭: 마스킹 ↔ 해제 (초기값은 서버의 `masked_by_default`)
   - 빈 영역 드래그: 수동 박스 추가 / 박스 드래그: 이동 / 모서리 핸들: 크기 조절
   - `Delete`·`Backspace`: 선택 박스 삭제, 방향키: 1px 이동(Shift 10px), `Esc`: 선택 해제
   - 우측 목록의 체크박스와 캔버스 선택은 서로 동기화됩니다.
4. 민감도(strict / balanced / relaxed)나 탐지 모드(rules / rules+entropy / rules+ai / full)를 바꾸면 현재 이미지로 다시 탐지합니다. 수동으로 추가한 박스는 유지됩니다.
5. 마스크 색을 고른 뒤 `PNG 다운로드` 또는 `클립보드에 복사`. (탐지 중에는 내보내기가 비활성화됩니다.)

## 마스킹·내보내기 보안 규칙 (반드시 유지)

1. **마스크는 불투명 단색 사각형(`fillRect`)만 사용한다.**
   블러·픽셀화·모자이크는 Depix, Unredacter 같은 도구로 복원될 수 있으므로 옵션으로도 제공하지 않으며 구현 자체를 하지 않는다. 마스크 색은 알파 없는 `#rrggbb` 만 허용한다.
2. **내보내기는 항상 새로 인코딩한다.**
   원본 해상도의 새 오프스크린 캔버스를 만들고 → 디코드된 원본 픽셀을 그리고 → 마스킹된 박스마다 `fillRect` → `canvas.toBlob('image/png')`.
   원본 파일 바이트는 재사용하거나 그대로 전달하지 않는다. 따라서 EXIF 등 메타데이터나 파일 뒤에 남은 잘린 데이터(aCropalypse 유형)가 결과물에 남을 수 없다.
3. **마스크 좌표는 정수 픽셀로 바깥쪽 반올림한다.** (`toExportRect`: floor / ceil)
   가장자리에 반투명 안티앨리어싱 픽셀이 남아 원본이 비치는 일을 막는다.
4. **검토 화면의 미리보기도 동일한 불투명 단색으로 그린다.** 보이는 것과 내보내는 것이 같다.
5. **저장·로그 금지.** 이미지와 탐지 결과는 메모리에만 두며 localStorage / IndexedDB 에 저장하지 않는다. 이미지 데이터나 탐지 내용을 콘솔에 출력하지 않는다. 원본 파일명도 서버로 보내지 않는다(`image.png` 등으로 대체).
6. 서버 응답에 `masked_by_default` 가 없거나 형식이 이상하면 안전한 쪽(마스킹)으로 처리한다.

관련 코드: `src/lib/exportImage.ts`(내보내기), `src/lib/coords.ts`(좌표 변환), `src/lib/render.ts`(미리보기).

## 좌표계

박스 상태는 항상 **원본 이미지 픽셀**로만 저장합니다. 변환은 `src/lib/coords.ts` 의 순수 함수로만 수행합니다.

| 좌표계 | 설명 |
| --- | --- |
| image | 원본 이미지 픽셀 — 백엔드 `box`, 내보내기 |
| css | 뷰포트에 맞게 축소된 캔버스의 CSS 픽셀 (`fitView`) |
| backing | 캔버스 백킹 스토어 = css × `devicePixelRatio` (`backingStoreSize`) |

포인터 입력은 `getBoundingClientRect()` 기준으로 image 좌표로 변환(`clientToImage`)하므로 축소 비율·브라우저 줌·DPR 과 무관하게 정확합니다.

## 구조

```
src/
  App.tsx                   입력(붙여넣기/드롭/파일), 탐지 요청, 상태, 내보내기 동작
  components/ReviewCanvas.tsx  캔버스 검토 UI (선택·토글·추가·이동·리사이즈)
  components/BoxList.tsx       박스 목록
  lib/coords.ts             좌표 변환·히트 테스트 (순수 함수, 테스트 있음)
  lib/api.ts                POST {VITE_API_BASE}/detect 호출, 응답 검증
  lib/boxes.ts              타입 라벨/그룹 색상/마스크 색상, 박스 변환
  lib/render.ts             검토 캔버스 그리기
  lib/exportImage.ts        마스킹 PNG 생성·다운로드·클립보드 복사
```
