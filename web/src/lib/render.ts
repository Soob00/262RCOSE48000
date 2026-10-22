import type { ReviewBox } from '../types'
import { formatConfidence, groupColor, isManual, typeLabel } from './boxes'
import { handlePoint, rectImageToCss, type HandleId, type Rect, type Size, type ViewTransform } from './coords'

export const HANDLE_SIZE_CSS = 9
const LABEL_FONT = '600 11px system-ui, "Malgun Gothic", "Apple SD Gothic Neo", sans-serif'
const LABEL_H = 16
const DRAFT_COLOR = '#34d399'
const HANDLES: readonly HandleId[] = ['nw', 'ne', 'sw', 'se']

export interface DrawOptions {
  bitmap: ImageBitmap
  view: ViewTransform
  /** 캔버스 백킹 스토어 크기 (canvas.width / canvas.height) */
  backing: Size
  boxes: readonly ReviewBox[]
  selectedId: string | null
  draft: Rect | null
  maskColor: string
}

function labelText(box: ReviewBox): string {
  return isManual(box) ? typeLabel(box.type) : `${typeLabel(box.type)} ${formatConfidence(box.confidence)}`
}

function drawLabel(ctx: CanvasRenderingContext2D, text: string, r: Rect, color: string, view: ViewTransform): void {
  ctx.font = LABEL_FONT
  ctx.textBaseline = 'middle'
  const w = Math.ceil(ctx.measureText(text).width) + 8
  // 기본은 박스 위, 공간이 없으면 박스 안쪽 상단
  let y = r.y - LABEL_H
  if (y < 0) y = r.y
  let x = r.x
  if (x + w > view.cssWidth) x = Math.max(0, view.cssWidth - w)
  ctx.fillStyle = color
  ctx.fillRect(x, y, w, LABEL_H)
  ctx.fillStyle = '#0b0b0d'
  ctx.fillText(text, x + 4, y + LABEL_H / 2 + 0.5)
}

function drawBox(ctx: CanvasRenderingContext2D, box: ReviewBox, opts: DrawOptions, selected: boolean): void {
  const r = rectImageToCss(box.rect, opts.view)
  const color = groupColor(box.type)

  if (box.masked) {
    // 미리보기도 내보내기와 동일하게 불투명 단색으로 채운다.
    ctx.fillStyle = opts.maskColor
    ctx.fillRect(r.x, r.y, r.w, r.h)
  }

  ctx.lineWidth = selected ? 2.5 : 1.5
  ctx.strokeStyle = color
  ctx.setLineDash(box.masked ? [] : [5, 3])
  ctx.strokeRect(r.x, r.y, r.w, r.h)
  ctx.setLineDash([])

  if (selected) {
    // 선택 표시: 바깥쪽 흰색 테두리
    ctx.lineWidth = 1
    ctx.strokeStyle = '#ffffff'
    ctx.strokeRect(r.x - 2.5, r.y - 2.5, r.w + 5, r.h + 5)
  }

  drawLabel(ctx, labelText(box), r, color, opts.view)

  if (selected) {
    const half = HANDLE_SIZE_CSS / 2
    for (const h of HANDLES) {
      const p = handlePoint(r, h)
      ctx.fillStyle = '#ffffff'
      ctx.fillRect(p.x - half, p.y - half, HANDLE_SIZE_CSS, HANDLE_SIZE_CSS)
      ctx.lineWidth = 1.5
      ctx.strokeStyle = color
      ctx.strokeRect(p.x - half, p.y - half, HANDLE_SIZE_CSS, HANDLE_SIZE_CSS)
    }
  }
}

export function drawReview(ctx: CanvasRenderingContext2D, opts: DrawOptions): void {
  const { backing, view } = opts

  // 1) 백킹 스토어 픽셀 좌표로 이미지를 그린다.
  ctx.setTransform(1, 0, 0, 1, 0, 0)
  ctx.clearRect(0, 0, backing.width, backing.height)
  ctx.imageSmoothingEnabled = true
  ctx.imageSmoothingQuality = 'high'
  ctx.drawImage(opts.bitmap, 0, 0, backing.width, backing.height)

  // 2) 이후는 CSS 픽셀 좌표로 그린다. (백킹 크기 반올림 오차까지 흡수)
  if (view.cssWidth <= 0 || view.cssHeight <= 0) return
  ctx.setTransform(backing.width / view.cssWidth, 0, 0, backing.height / view.cssHeight, 0, 0)

  let selected: ReviewBox | null = null
  for (const box of opts.boxes) {
    if (box.id === opts.selectedId) {
      selected = box
      continue
    }
    drawBox(ctx, box, opts, false)
  }
  if (selected) drawBox(ctx, selected, opts, true)

  if (opts.draft) {
    const r = rectImageToCss(opts.draft, view)
    ctx.fillStyle = 'rgba(52, 211, 153, 0.18)'
    ctx.fillRect(r.x, r.y, r.w, r.h)
    ctx.lineWidth = 1.5
    ctx.strokeStyle = DRAFT_COLOR
    ctx.setLineDash([6, 4])
    ctx.strokeRect(r.x, r.y, r.w, r.h)
    ctx.setLineDash([])
  }
}
