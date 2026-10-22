import { type CSSProperties, type PointerEvent, useRef, useState } from 'react'
import { type Box, clamp, fromCorners, moveBy, type Rect } from './boxes.ts'
import { typeInfo } from './taxonomy.ts'

interface Props {
  url: string
  size: [number, number] | null
  boxes: Box[]
  selected: string | null
  loading: boolean
  labeling: boolean // 라벨링 모드에서는 가림 여부를 보여 주지 않는다 (모든 박스가 정답 후보)
  onLoad: (size: [number, number]) => void
  onBoxClick: (id: string) => void
  onSelect: (id: string | null) => void
  onChange: (id: string, box: Rect) => void
  onAdd: (box: Rect) => void
}

// 마우스를 누른 뒤 무엇을 하는 중인가. 좌표는 전부 원본 이미지 픽셀, cx·cy만 화면 좌표(클릭/드래그 구분용)
type Gesture =
  | { kind: 'draw'; ax: number; ay: number; cx: number; cy: number; rect: Rect | null }
  | { kind: 'move'; id: string; ax: number; ay: number; cx: number; cy: number; orig: Rect; moved: boolean }
  | { kind: 'resize'; id: string; ax: number; ay: number; ox: number; oy: number } // ax·ay = 반대편 모서리(고정점), ox·oy = 잡은 점→모서리

const DRAG_PX = 3 // 화면에서 이만큼 움직여야 클릭이 아니라 드래그로 본다
const CORNERS = ['nw', 'ne', 'sw', 'se'] as const
const usable = (r: Rect) => r[2] >= 2 && r[3] >= 2

// 박스 좌표는 원본 픽셀이다. 이미지 크기 대비 %로 놓으면 화면에서 축소돼도 따로 비율을 곱할 필요가 없다.
const pct = (v: number, total: number) => `${(v / total) * 100}%`
const place = ([x, y, w, h]: Rect, [W, H]: [number, number]) => ({ left: pct(x, W), top: pct(y, H), width: pct(w, W), height: pct(h, H) })

export default function Viewer({ url, size, boxes, selected, loading, labeling, onLoad, onBoxClick, onSelect, onChange, onAdd }: Props) {
  const stage = useRef<HTMLDivElement>(null)
  const gesture = useRef<Gesture | null>(null)
  const [draft, setDraft] = useState<Rect | null>(null)

  // 화면 좌표 → 원본 이미지 픽셀. 이미지 밖으로 끌면 가장자리에 붙는다
  function toImage(e: PointerEvent, [W, H]: [number, number]): [number, number] {
    const r = stage.current!.getBoundingClientRect()
    return [clamp(((e.clientX - r.left) / r.width) * W, 0, W), clamp(((e.clientY - r.top) / r.height) * H, 0, H)]
  }

  function onPointerDown(e: PointerEvent<HTMLDivElement>) {
    if (e.button !== 0 || !size || loading) return
    const el = e.target as HTMLElement
    const b = boxes.find((b) => b.id === el.closest<HTMLElement>('[data-id]')?.dataset.id)
    const corner = el.dataset.corner
    const [px, py] = toImage(e, size)
    if (b && corner) {
      const [x, y, w, h] = b.box
      const [west, north] = [corner.includes('w'), corner.includes('n')]
      // 손잡이를 모서리에서 몇 px 떨어진 곳을 잡아도 모서리가 마우스로 튀지 않게 그 차이를 기억한다
      gesture.current = {
        kind: 'resize', id: b.id,
        ax: west ? x + w : x, ay: north ? y + h : y,
        ox: (west ? x : x + w) - px, oy: (north ? y : y + h) - py,
      }
    } else if (b) {
      gesture.current = { kind: 'move', id: b.id, ax: px, ay: py, cx: e.clientX, cy: e.clientY, orig: b.box, moved: false }
    } else {
      gesture.current = { kind: 'draw', ax: px, ay: py, cx: e.clientX, cy: e.clientY, rect: null }
    }
    // 앞서 누른 체크박스에 포커스가 남아 있으면 Space가 그쪽으로 간다 — 키보드 조작이 선택 박스에 가게 놓아 준다
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur()
    e.currentTarget.setPointerCapture(e.pointerId)
    e.preventDefault() // 브라우저 기본 동작(이미지 끌기·글자 선택) 방지
  }

  function onPointerMove(e: PointerEvent<HTMLDivElement>) {
    const g = gesture.current
    if (!g || !size) return
    const [px, py] = toImage(e, size)
    if (g.kind === 'resize') {
      const r = fromCorners(g.ax, g.ay, clamp(px + g.ox, 0, size[0]), clamp(py + g.oy, 0, size[1]))
      if (usable(r)) onChange(g.id, r)
      return
    }
    const started = g.kind === 'move' ? g.moved : g.rect !== null
    if (!started && Math.hypot(e.clientX - g.cx, e.clientY - g.cy) < DRAG_PX) return
    if (g.kind === 'move') {
      g.moved = true
      onChange(g.id, moveBy(g.orig, px - g.ax, py - g.ay, size))
    } else {
      g.rect = fromCorners(g.ax, g.ay, px, py)
      setDraft(g.rect)
    }
  }

  function onPointerUp() {
    const g = gesture.current
    gesture.current = null
    setDraft(null)
    if (!g) return
    if (g.kind === 'draw') {
      if (g.rect && usable(g.rect)) onAdd(g.rect)
      else onSelect(null) // 빈 곳 클릭 = 선택 해제
    } else if (g.kind === 'move' && !g.moved) {
      onBoxClick(g.id) // 움직이지 않았으면 클릭 = 켜고 끄기
    } else {
      onSelect(g.id) // 옮기거나 크기를 바꾼 박스는 선택만 (가림 상태는 그대로)
    }
  }

  return (
    <div className="viewer">
      <div
        ref={stage}
        className="stage"
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onPointerCancel={() => {
          gesture.current = null
          setDraft(null)
        }}
      >
        <img
          src={url}
          alt="검사할 스크린샷"
          draggable={false}
          onLoad={(e) => onLoad([e.currentTarget.naturalWidth, e.currentTarget.naturalHeight])}
        />
        {size &&
          boxes.map((b) => {
            const info = typeInfo(b.type)
            return (
              <div
                key={b.id}
                data-id={b.id}
                className={`box${b.masked || labeling ? '' : ' off'}${b.id === selected ? ' selected' : ''}`}
                style={{ ...place(b.box, size), '--color': info.color } as CSSProperties}
                title={labeling ? '클릭: 선택 · 드래그: 이동' : b.masked ? '클릭: 가리지 않기 · 드래그: 이동' : '클릭: 가리기 · 드래그: 이동'}
              >
                <span className="tag">
                  {info.label}
                  {b.confidence !== null && ` ${Math.round(b.confidence * 100)}%`}
                </span>
                {CORNERS.map((c) => (
                  <span key={c} className={`handle ${c}`} data-corner={c} />
                ))}
              </div>
            )
          })}
        {size && draft && <div className="box draft" style={place(draft, size)} />}
        {loading && (
          <div className="busy">
            <span className="spinner" />
            탐지 중…
          </div>
        )}
      </div>
    </div>
  )
}
