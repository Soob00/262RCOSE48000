/**
 * 좌표 변환 순수 함수 모음.
 *
 * 세 가지 좌표계를 다룬다.
 *  1. image  : 원본 이미지 픽셀 (백엔드 box 좌표, 내보내기 좌표)
 *  2. css    : 화면에 표시되는 캔버스의 CSS 픽셀 (뷰포트에 맞게 축소됨)
 *  3. backing: 캔버스 백킹 스토어 픽셀 (= css * devicePixelRatio, 정수로 반올림)
 *
 * 박스 상태는 항상 image 좌표로만 저장하고, 그리기/입력 시에만 변환한다.
 */

export interface Size {
  width: number
  height: number
}

export interface Point {
  x: number
  y: number
}

/** x, y 는 좌상단. w, h 는 항상 0 이상. */
export interface Rect {
  x: number
  y: number
  w: number
  h: number
}

/** getBoundingClientRect() 결과 중 필요한 부분 */
export interface ClientBounds {
  left: number
  top: number
  width: number
  height: number
}

export interface ViewTransform {
  /** image 1px 이 차지하는 CSS px 수 */
  scale: number
  cssWidth: number
  cssHeight: number
}

export type HandleId = 'nw' | 'ne' | 'sw' | 'se'

const MIN_SCALE = 1e-6

/** 이미지를 컨테이너 안에 비율을 유지하며 맞춘다. 기본적으로 확대(업스케일)는 하지 않는다. */
export function fitView(image: Size, container: Size, maxScale = 1): ViewTransform {
  if (image.width <= 0 || image.height <= 0) {
    return { scale: 1, cssWidth: 0, cssHeight: 0 }
  }
  const raw = Math.min(container.width / image.width, container.height / image.height, maxScale)
  const scale = Number.isFinite(raw) && raw > MIN_SCALE ? raw : MIN_SCALE
  return { scale, cssWidth: image.width * scale, cssHeight: image.height * scale }
}

/** CSS 크기와 devicePixelRatio 로부터 캔버스 백킹 스토어 크기(정수)를 구한다. */
export function backingStoreSize(css: Size, dpr: number): Size {
  const ratio = Number.isFinite(dpr) && dpr > 0 ? dpr : 1
  return {
    width: Math.max(1, Math.round(css.width * ratio)),
    height: Math.max(1, Math.round(css.height * ratio)),
  }
}

export function imageToCss(p: Point, view: ViewTransform): Point {
  return { x: p.x * view.scale, y: p.y * view.scale }
}

export function cssToImage(p: Point, view: ViewTransform): Point {
  return { x: p.x / view.scale, y: p.y / view.scale }
}

export function rectImageToCss(r: Rect, view: ViewTransform): Rect {
  return { x: r.x * view.scale, y: r.y * view.scale, w: r.w * view.scale, h: r.h * view.scale }
}

/**
 * 포인터 이벤트의 clientX/clientY 를 원본 이미지 좌표로 변환한다.
 * 실제 렌더된 bounds 를 기준으로 하므로 CSS 축소, 페이지 줌, DPR 과 무관하게 정확하다.
 */
export function clientToImage(client: Point, bounds: ClientBounds, image: Size): Point {
  if (bounds.width <= 0 || bounds.height <= 0) return { x: 0, y: 0 }
  return {
    x: ((client.x - bounds.left) / bounds.width) * image.width,
    y: ((client.y - bounds.top) / bounds.height) * image.height,
  }
}

export function clampPoint(p: Point, image: Size): Point {
  return {
    x: Math.min(Math.max(p.x, 0), image.width),
    y: Math.min(Math.max(p.y, 0), image.height),
  }
}

/** 임의의 두 꼭짓점으로부터 w, h >= 0 인 사각형을 만든다. */
export function normalizeRect(a: Point, b: Point): Rect {
  const x = Math.min(a.x, b.x)
  const y = Math.min(a.y, b.y)
  return { x, y, w: Math.abs(a.x - b.x), h: Math.abs(a.y - b.y) }
}

/** 사각형과 이미지 영역의 교집합. 겹치지 않으면 w 또는 h 가 0 이 된다. */
export function clampRect(r: Rect, image: Size): Rect {
  const x0 = Math.min(Math.max(r.x, 0), image.width)
  const y0 = Math.min(Math.max(r.y, 0), image.height)
  const x1 = Math.min(Math.max(r.x + r.w, 0), image.width)
  const y1 = Math.min(Math.max(r.y + r.h, 0), image.height)
  return { x: x0, y: y0, w: Math.max(0, x1 - x0), h: Math.max(0, y1 - y0) }
}

/** 크기를 유지한 채 이동하되 이미지 밖으로 나가지 않게 한다. */
export function moveRectWithin(r: Rect, dx: number, dy: number, image: Size): Rect {
  const maxX = Math.max(0, image.width - r.w)
  const maxY = Math.max(0, image.height - r.h)
  return {
    x: Math.min(Math.max(r.x + dx, 0), maxX),
    y: Math.min(Math.max(r.y + dy, 0), maxY),
    w: r.w,
    h: r.h,
  }
}

export function scaleRect(r: Rect, sx: number, sy: number): Rect {
  return { x: r.x * sx, y: r.y * sy, w: r.w * sx, h: r.h * sy }
}

export function rectArea(r: Rect): number {
  return r.w * r.h
}

export function pointInRect(p: Point, r: Rect, pad = 0): boolean {
  return p.x >= r.x - pad && p.x <= r.x + r.w + pad && p.y >= r.y - pad && p.y <= r.y + r.h + pad
}

/**
 * 점을 포함하는 사각형 중 면적이 가장 작은 것의 인덱스. 없으면 -1.
 * (큰 박스 안의 작은 박스도 선택할 수 있도록 가장 작은 것을 우선한다.)
 */
export function hitTestRects(p: Point, rects: readonly Rect[], pad = 0): number {
  let best = -1
  let bestArea = Infinity
  rects.forEach((r, i) => {
    if (!pointInRect(p, r, pad)) return
    const area = rectArea(r)
    if (area < bestArea) {
      best = i
      bestArea = area
    }
  })
  return best
}

export function handlePoint(r: Rect, handle: HandleId): Point {
  return {
    x: handle === 'nw' || handle === 'sw' ? r.x : r.x + r.w,
    y: handle === 'nw' || handle === 'ne' ? r.y : r.y + r.h,
  }
}

export function oppositeHandle(handle: HandleId): HandleId {
  const map: Record<HandleId, HandleId> = { nw: 'se', ne: 'sw', sw: 'ne', se: 'nw' }
  return map[handle]
}

const HANDLES: readonly HandleId[] = ['nw', 'ne', 'sw', 'se']

/** tolerance 는 image 좌표 단위 (= CSS 허용 반경 / view.scale). 가장 가까운 핸들을 반환. */
export function hitTestHandle(p: Point, r: Rect, tolerance: number): HandleId | null {
  let best: HandleId | null = null
  let bestDist = Infinity
  for (const h of HANDLES) {
    const hp = handlePoint(r, h)
    const dx = Math.abs(p.x - hp.x)
    const dy = Math.abs(p.y - hp.y)
    if (dx > tolerance || dy > tolerance) continue
    const dist = Math.max(dx, dy)
    if (dist < bestDist) {
      best = h
      bestDist = dist
    }
  }
  return best
}

/**
 * 고정된 꼭짓점(anchor)과 드래그 중인 점으로 사각형을 다시 만든다.
 * 반대편으로 넘겨 끌어도(뒤집힘) 정상 동작하며, 최소 크기와 이미지 경계를 보장한다.
 */
export function resizeRect(anchor: Point, dragged: Point, image: Size, minSize = 1): Rect {
  const r = normalizeRect(clampPoint(anchor, image), clampPoint(dragged, image))
  const w = Math.min(Math.max(r.w, minSize), image.width)
  const h = Math.min(Math.max(r.h, minSize), image.height)
  // 최소 크기 보정 시 anchor 쪽 변이 움직이지 않도록 방향을 고려한다.
  let x = dragged.x < anchor.x ? Math.min(anchor.x, image.width) - w : r.x
  let y = dragged.y < anchor.y ? Math.min(anchor.y, image.height) - h : r.y
  x = Math.min(Math.max(x, 0), image.width - w)
  y = Math.min(Math.max(y, 0), image.height - h)
  return { x, y, w, h }
}

/**
 * 내보내기용 정수 픽셀 사각형. 마스크가 원래 영역을 항상 완전히 덮도록
 * 바깥쪽으로 반올림(floor / ceil)하고 이미지 경계로 자른다. 비면 null.
 */
export function toExportRect(r: Rect, image: Size): Rect | null {
  const x0 = Math.max(0, Math.floor(r.x))
  const y0 = Math.max(0, Math.floor(r.y))
  const x1 = Math.min(image.width, Math.ceil(r.x + r.w))
  const y1 = Math.min(image.height, Math.ceil(r.y + r.h))
  if (!(x1 > x0) || !(y1 > y0)) return null
  return { x: x0, y: y0, w: x1 - x0, h: y1 - y0 }
}
