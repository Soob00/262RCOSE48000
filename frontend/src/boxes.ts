import type { DetectBox, Reason, Source } from './api.ts'
import { knownType } from './taxonomy.ts'

export type Rect = [number, number, number, number] // 원본 이미지 픽셀 x, y, w, h

export interface Box {
  id: string
  spanId: string
  type: string
  confidence: number | null // 수동 추가 박스는 없음
  box: Rect
  source: Source | 'manual'
  maskedByDefault: boolean
  masked: boolean // 켜짐 = 내보낼 때 가린다
  reason: Reason | null // 서버가 준 근거. needs_review면 목록에 '확인 필요'를 붙인다
  text: string // 라벨링 모드에서 주석자가 적는 화면 속 가짜 값. 서버는 글자를 주지 않는다
}

// 구버전 서버의 빈 ID를 보완한다. 모르는 유형은 가린 상태로 검수하게 한다.
export function fromResponse(boxes: DetectBox[], excluded: string[] = []): Box[] {
  return boxes.map((b, i) => {
    const id = b.id || `b${i}`
    const known = knownType(b.type)
    const masked = !known || b.masked_by_default
    return {
      id,
      spanId: b.span_id || id,
      // 공유 링크(D4)는 서버가 hash_or_id + reason으로 보낸다 — 화면에는 '공유 링크'로 보여 준다(taxonomy의 라벨 전용 타입)
      type: b.reason === 'share_link' ? 'share_link' : b.type,
      confidence: b.confidence,
      box: b.box,
      source: b.source,
      maskedByDefault: masked,
      masked: !known || (masked && !excluded.includes(b.type)),
      reason: b.reason ?? null,
      text: '',
    }
  })
}

// 사용자가 드래그로 추가한 박스. 기본 켜짐이고, 다시 /detect를 해도 남는다
export function manualBox(id: string, box: Rect): Box {
  return { id, spanId: id, type: 'manual', confidence: null, box, source: 'manual', maskedByDefault: true, masked: true, reason: null, text: '' }
}

// 다시 탐지하면(프리셋 변경) 서버 박스는 새 결과로 전부 바꾸고, 사용자가 직접 추가한 박스만 남긴다
export const replaceServerBoxes = (boxes: Box[], fresh: Box[]) => [...boxes.filter((b) => b.source === 'manual'), ...fresh]

// 목록 순서: 위→아래, 같은 높이면 왼쪽→오른쪽. 추가·이동한 박스도 같은 규칙으로 끼워 넣는다
export const byPosition = (a: Box, b: Box) => a.box[1] - b.box[1] || a.box[0] - b.box[0]

// 같은 span_id(줄바꿈으로 쪼개진 한 시크릿)는 같이 켜고 끈다 — 한 줄만 꺼서 나머지가 새는 사고를 막는다
export function toggleSpan(boxes: Box[], id: string): Box[] {
  const target = boxes.find((b) => b.id === id)
  if (!target) return boxes
  return boxes.map((b) => (b.spanId === target.spanId ? { ...b, masked: !target.masked } : b))
}

// 여러 박스를 한 값(같은 span_id)으로 묶는다. 이미 다른 줄과 묶여 있던 박스는 그 묶음째 합친다
export function linkSpans(boxes: Box[], ids: string[]): Box[] {
  const picked = boxes.filter((b) => ids.includes(b.id)).sort(byPosition)
  if (picked.length < 2) return boxes
  const spans = new Set(picked.map((b) => b.spanId))
  return boxes.map((b) => (spans.has(b.spanId) ? { ...b, spanId: picked[0].spanId } : b))
}

// 묶음에서 한 박스만 뺀다. spanId는 다른 박스와 겹치지 않는 새 값을 받아야 한다
export const unlinkBox = (boxes: Box[], id: string, spanId: string): Box[] =>
  boxes.map((b) => (b.id === id ? { ...b, spanId } : b))

// 전부 가리기 / 전부 해제 / 기본값으로(서버가 준 masked_by_default, 수동 추가는 켜짐)
export function setAll(boxes: Box[], to: 'on' | 'off' | 'default'): Box[] {
  return boxes.map((b) => ({ ...b, masked: to === 'default' ? b.maskedByDefault : to === 'on' }))
}

export const clamp = (v: number, lo: number, hi: number) => Math.min(Math.max(v, lo), hi)

// 크기는 그대로, 이미지 밖으로 나가지 않게 옮긴다
export function moveBy([x, y, w, h]: Rect, dx: number, dy: number, [W, H]: [number, number]): Rect {
  return [clamp(x + dx, 0, W - w), clamp(y + dy, 0, H - h), w, h]
}

// 고정점과 현재 점 → 사각형. 어느 방향으로 끌어도 w·h가 양수가 된다
export function fromCorners(ax: number, ay: number, bx: number, by: number): Rect {
  return [Math.min(ax, bx), Math.min(ay, by), Math.abs(bx - ax), Math.abs(by - ay)]
}
