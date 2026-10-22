import type { DetectBox, Source } from './api.ts'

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
}

// 백엔드가 id·span_id를 채우기 전까지는 박스마다 id를 붙이고, 그 id를 묶음 id로도 쓴다
export function fromResponse(boxes: DetectBox[]): Box[] {
  return boxes.map((b, i) => {
    const id = b.id || `b${i}`
    return {
      id,
      spanId: b.span_id || id,
      type: b.type,
      confidence: b.confidence,
      box: b.box,
      source: b.source,
      maskedByDefault: b.masked_by_default,
      masked: b.masked_by_default,
    }
  })
}

// 사용자가 드래그로 추가한 박스. 기본 켜짐이고, 다시 /detect를 해도 남는다
export function manualBox(id: string, box: Rect): Box {
  return { id, spanId: id, type: 'manual', confidence: null, box, source: 'manual', maskedByDefault: true, masked: true }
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
