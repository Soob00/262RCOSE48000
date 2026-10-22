import { type Box, byPosition } from './boxes.ts'
import { typeInfo } from './taxonomy.ts'

// 평가셋 정답 형식: docs/contracts.md 6절, evalset/README.md
export const SCREEN_KINDS = [
  { id: 'terminal', label: '터미널' },
  { id: 'ide', label: 'IDE·설정 파일' },
  { id: 'devtools', label: '개발자 도구' },
  { id: 'error_page', label: '로그·에러 페이지' },
  { id: 'chat', label: '채팅·메신저' },
  { id: 'admin', label: '관리자 화면' },
  { id: 'other', label: '기타' },
]
export const CONDITIONS = [
  { id: 'dark', label: '다크 테마' },
  { id: 'wrapped', label: '줄바꿈' },
  { id: 'occluded', label: '일부 가림' },
  { id: 'recompressed', label: '재압축' },
]

export interface ScreenMeta {
  file: string // 원본 파일명 (평가셋은 <종류>_<번호>.png). 붙여넣은 이미지는 이름이 없어서 직접 적는다
  screenKind: string
  conditions: string[]
  annotator: string
}

// 내보내기 전에 막아야 할 것. 비어 있으면 내보낼 수 있다
export function problems(boxes: Box[], meta: ScreenMeta): string[] {
  const out: string[] = []
  if (!meta.file.trim()) out.push('파일명')
  if (!meta.screenKind) out.push('화면 종류')
  if (!meta.annotator.trim()) out.push('작성자')
  const untyped = boxes.filter((b) => b.type === 'manual').length
  if (untyped) out.push(`타입을 고르지 않은 박스 ${untyped}개`)
  // text는 OCR이 값을 얼마나 틀리는지 재는 데 쓴다 — 가리는 타입은 필수, 보조 타입(더미 값·해시)은 선택
  const noText = boxes.filter((b) => b.type !== 'manual' && typeInfo(b.type).group !== 'aux' && !b.text.trim()).length
  if (noText) out.push(`값을 적지 않은 박스 ${noText}개`)
  return out
}

const round1 = (v: number) => Math.round(v * 10) / 10

// 목록 순서(위→아래, 왼쪽→오른쪽)대로 b0, b1…과 s0, s1…을 새로 매긴다. 화면 크기는 원본 픽셀
export function buildAnnotation(boxes: Box[], meta: ScreenMeta, [width, height]: [number, number]) {
  const rows = [...boxes].sort(byPosition)
  const spans = new Map<string, string>()
  for (const b of rows) if (!spans.has(b.spanId)) spans.set(b.spanId, `s${spans.size}`)
  return {
    format: 'pixelclean-annotation',
    version: 1,
    image: { file: meta.file.trim(), width, height },
    screen_kind: meta.screenKind,
    conditions: CONDITIONS.map((c) => c.id).filter((id) => meta.conditions.includes(id)),
    annotator: meta.annotator.trim(),
    boxes: rows.map((b, i) => ({ id: `b${i}`, span_id: spans.get(b.spanId)!, type: b.type, box: b.box.map(round1), text: b.text })),
  }
}
