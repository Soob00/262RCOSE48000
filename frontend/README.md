# frontend/ — 프론트 담당 자리

여기에 프론트 프로젝트를 만든다(프레임워크 자유). 명세는 [docs/FRONTEND_REQUEST.md](../docs/FRONTEND_REQUEST.md).

- 백엔드는 `http://localhost:8000` (실행법은 루트 README). 개발 서버 프록시: `/api` → `http://localhost:8000`.
- `node_modules/`, `dist/`는 `frontend/.gitignore`가 제외한다.
- 시연 이미지: `../demo/*.png` (가짜 값).

## 실행 (React + TypeScript + Vite)

```
npm install
npm run dev      # http://localhost:5173 — 백엔드를 먼저 띄워 둘 것 (/?blind = 탐지 없이 라벨링만, docs/REDTEAM_GUIDE.md)
npm test         # 박스 묶음 로직 (node 내장 테스트, 22.6+)
npm run build    # 타입 검사 + dist/ 빌드
```

| 파일 | 역할 |
| --- | --- |
| `src/api.ts` | `/detect` 호출과 응답 타입 (계약: `docs/contracts.md` 2절) |
| `src/boxes.ts` | 응답 → 화면 박스 상태, 정렬, `span_id` 묶음 켜고 끄기 |
| `src/taxonomy.ts` | 타입별 한글 라벨·색 (`taxonomy.yaml` 사본, `/meta`가 생기면 교체) |
| `src/App.tsx` | 입력(붙여넣기·드롭·파일 선택)과 전체 상태 |
| `src/Viewer.tsx` / `src/BoxList.tsx` | 이미지 위 박스 / 오른쪽 박스 목록 |
