import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { PointerEvent as ReactPointerEvent } from 'react'
import type { LoadedImage, ReviewBox } from '../types'
import {
  backingStoreSize,
  clampPoint,
  clientToImage,
  fitView,
  handlePoint,
  hitTestHandle,
  hitTestRects,
  moveRectWithin,
  normalizeRect,
  oppositeHandle,
  resizeRect,
  type HandleId,
  type Point,
  type Rect,
  type Size,
} from '../lib/coords'
import { drawReview, HANDLE_SIZE_CSS } from '../lib/render'

/** 새 박스/리사이즈의 최소 크기 (원본 이미지 px) */
const MIN_BOX_SIZE = 4
/** 클릭과 드래그를 구분하는 이동 거리 (화면 px) */
const DRAG_THRESHOLD = 4
/** 핸들 히트 허용 반경 (CSS px) */
const HANDLE_HIT_CSS = HANDLE_SIZE_CSS / 2 + 4

type Drag =
  | { kind: 'create'; start: Point; startClient: Point; moved: boolean }
  | { kind: 'move'; id: string; start: Point; startClient: Point; orig: Rect; moved: boolean }
  | { kind: 'resize'; id: string; anchor: Point }

interface Props {
  image: LoadedImage
  boxes: readonly ReviewBox[]
  selectedId: string | null
  maskColor: string
  onSelect: (id: string | null) => void
  onToggle: (id: string) => void
  onRectChange: (id: string, rect: Rect) => void
  onCreate: (rect: Rect) => void
}

function useDevicePixelRatio(): number {
  const [dpr, setDpr] = useState(() => window.devicePixelRatio || 1)
  useEffect(() => {
    // 모니터 이동·브라우저 줌으로 DPR 이 바뀌면 다시 그린다.
    const mq = window.matchMedia(`(resolution: ${dpr}dppx)`)
    const onChange = () => setDpr(window.devicePixelRatio || 1)
    mq.addEventListener('change', onChange)
    return () => mq.removeEventListener('change', onChange)
  }, [dpr])
  return dpr
}

function cursorForHandle(h: HandleId): string {
  return h === 'nw' || h === 'se' ? 'nwse-resize' : 'nesw-resize'
}

export function ReviewCanvas({ image, boxes, selectedId, maskColor, onSelect, onToggle, onRectChange, onCreate }: Props) {
  const hostRef = useRef<HTMLDivElement>(null)
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const dragRef = useRef<Drag | null>(null)
  const [container, setContainer] = useState<Size>({ width: 0, height: 0 })
  const [draft, setDraft] = useState<Rect | null>(null)
  const dpr = useDevicePixelRatio()

  const imageSize = useMemo<Size>(() => ({ width: image.width, height: image.height }), [image.width, image.height])
  const view = useMemo(() => fitView(imageSize, container), [imageSize, container])
  const backing = useMemo(
    () => backingStoreSize({ width: view.cssWidth, height: view.cssHeight }, dpr),
    [view.cssWidth, view.cssHeight, dpr],
  )

  // 컨테이너 크기 추적 (host 는 absolute 배치라 캔버스 크기에 영향을 받지 않는다)
  useEffect(() => {
    const host = hostRef.current
    if (!host) return
    const update = () => setContainer({ width: host.clientWidth, height: host.clientHeight })
    update()
    const ro = new ResizeObserver(update)
    ro.observe(host)
    return () => ro.disconnect()
  }, [])

  // 그리기
  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas || container.width === 0 || container.height === 0) return
    if (canvas.width !== backing.width) canvas.width = backing.width
    if (canvas.height !== backing.height) canvas.height = backing.height
    const ctx = canvas.getContext('2d')
    if (!ctx) return
    drawReview(ctx, { bitmap: image.bitmap, view, backing, boxes, selectedId, draft, maskColor })
  }, [image, view, backing, boxes, selectedId, draft, maskColor, container])

  const toImagePoint = useCallback(
    (e: { clientX: number; clientY: number }): Point => {
      const canvas = canvasRef.current
      if (!canvas) return { x: 0, y: 0 }
      const p = clientToImage({ x: e.clientX, y: e.clientY }, canvas.getBoundingClientRect(), imageSize)
      return clampPoint(p, imageSize)
    },
    [imageSize],
  )

  const hitTest = useCallback(
    (p: Point): { handle: HandleId; box: ReviewBox } | { handle: null; box: ReviewBox | null } => {
      const selected = selectedId ? boxes.find((b) => b.id === selectedId) : undefined
      if (selected) {
        const handle = hitTestHandle(p, selected.rect, HANDLE_HIT_CSS / view.scale)
        if (handle) return { handle, box: selected }
      }
      // 아주 작은 박스도 잡을 수 있도록 2 CSS px 여유를 둔다.
      const idx = hitTestRects(p, boxes.map((b) => b.rect), 2 / view.scale)
      return { handle: null, box: idx >= 0 ? boxes[idx] : null }
    },
    [boxes, selectedId, view.scale],
  )

  const onPointerDown = (e: ReactPointerEvent<HTMLCanvasElement>) => {
    if (e.button !== 0 || dragRef.current) return
    const p = toImagePoint(e)
    const startClient = { x: e.clientX, y: e.clientY }
    const hit = hitTest(p)
    if (hit.handle) {
      dragRef.current = { kind: 'resize', id: hit.box.id, anchor: handlePoint(hit.box.rect, oppositeHandle(hit.handle)) }
    } else if (hit.box) {
      onSelect(hit.box.id)
      dragRef.current = { kind: 'move', id: hit.box.id, start: p, startClient, orig: hit.box.rect, moved: false }
    } else {
      onSelect(null)
      dragRef.current = { kind: 'create', start: p, startClient, moved: false }
    }
    e.currentTarget.setPointerCapture(e.pointerId)
    e.preventDefault()
  }

  const onPointerMove = (e: ReactPointerEvent<HTMLCanvasElement>) => {
    const p = toImagePoint(e)
    const drag = dragRef.current
    if (!drag) {
      const hit = hitTest(p)
      e.currentTarget.style.cursor = hit.handle ? cursorForHandle(hit.handle) : hit.box ? 'pointer' : 'crosshair'
      return
    }
    if (drag.kind === 'resize') {
      onRectChange(drag.id, resizeRect(drag.anchor, p, imageSize, MIN_BOX_SIZE))
      return
    }
    if (!drag.moved) {
      const dist = Math.hypot(e.clientX - drag.startClient.x, e.clientY - drag.startClient.y)
      if (dist < DRAG_THRESHOLD) return
      drag.moved = true
    }
    if (drag.kind === 'move') {
      e.currentTarget.style.cursor = 'move'
      onRectChange(drag.id, moveRectWithin(drag.orig, p.x - drag.start.x, p.y - drag.start.y, imageSize))
    } else {
      setDraft(normalizeRect(drag.start, p))
    }
  }

  const finishDrag = (e: ReactPointerEvent<HTMLCanvasElement>, cancelled: boolean) => {
    const drag = dragRef.current
    dragRef.current = null
    if (e.currentTarget.hasPointerCapture(e.pointerId)) e.currentTarget.releasePointerCapture(e.pointerId)
    if (!drag) return
    if (drag.kind === 'move') {
      if (cancelled) onRectChange(drag.id, drag.orig)
      else if (!drag.moved) onToggle(drag.id) // 이동 없이 뗐으면 클릭 → 마스킹 토글
    } else if (drag.kind === 'create') {
      setDraft(null)
      if (!cancelled && drag.moved) {
        const rect = normalizeRect(drag.start, toImagePoint(e))
        if (rect.w >= MIN_BOX_SIZE && rect.h >= MIN_BOX_SIZE) onCreate(rect)
      }
    }
  }

  return (
    <div className="canvas-host" ref={hostRef}>
      <canvas
        ref={canvasRef}
        className="review-canvas"
        style={{ width: `${view.cssWidth}px`, height: `${view.cssHeight}px` }}
        role="img"
        aria-label="마스킹 검토 캔버스. 박스를 클릭하면 마스킹이 전환되고, 빈 영역을 드래그하면 박스가 추가됩니다."
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={(e) => finishDrag(e, false)}
        onPointerCancel={(e) => finishDrag(e, true)}
        onContextMenu={(e) => e.preventDefault()}
      />
    </div>
  )
}
