import { useEffect, useRef, useState } from 'react'
import { buildAnnotation, problems, type ScreenMeta } from './annotation.ts'
import { detect, type LatencyMs, type Preset, PRESETS } from './api.ts'
import BoxList from './BoxList.tsx'
import {
  type Box, fromResponse, linkSpans, manualBox, moveBy, type Rect, replaceServerBoxes, setAll, toggleSpan, unlinkBox,
} from './boxes.ts'
import { download, MASK_COLORS, renderMasked } from './export.ts'
import LabelPanel from './LabelPanel.tsx'
import Viewer from './Viewer.tsx'

const ACCEPTED = ['image/png', 'image/jpeg', 'image/webp']
const MAX_BYTES = 15 * 1024 * 1024 // 백엔드 상한과 같게. GET /meta가 생기면 limits.max_upload_bytes로 바꾼다
const ARROWS: Record<string, [number, number]> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }
// ?blind — 레드팀 평가셋 라벨링(docs/REDTEAM_GUIDE.md). 탐지를 부르지 않아 모델 박스가 정답에 섞이지 않는다. 백엔드 없이 돈다
const BLIND = new URLSearchParams(location.search).has('blind')

export default function App() {
  // 이미지는 메모리(object URL)에만 둔다 — 서버·로컬 저장소에 남기지 않는다
  const [image, setImage] = useState<{ file: File; url: string } | null>(null)
  const [size, setSize] = useState<[number, number] | null>(null) // 원본 픽셀 크기 (이미지가 뜬 뒤에 정해진다)
  const [boxes, setBoxes] = useState<Box[]>([])
  const [selected, setSelected] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [color, setColor] = useState(MASK_COLORS[0].value)
  const [preset, setPreset] = useState<Preset>('balanced')
  const [notice, setNotice] = useState<string | null>(null)
  const [latency, setLatency] = useState<(LatencyMs & { roundtrip: number }) | null>(null)
  const [dragging, setDragging] = useState(false) // 파일을 창 위로 끌고 오는 중
  // 라벨링 모드(평가셋 정답 만들기): 박스마다 타입·값을 적고 화면 정보를 붙여 JSON으로 내보낸다
  const [labeling, setLabeling] = useState(BLIND)
  const [meta, setMeta] = useState<ScreenMeta>({ file: '', screenKind: '', conditions: [], annotator: '' })
  const [picked, setPicked] = useState<string[]>([])
  const dirty = useRef(false) // 마지막 라벨 내보내기 뒤에 손댄 게 있나 — 새 이미지·탭 닫기 전에 물어본다
  const fileInput = useRef<HTMLInputElement>(null)
  const pending = useRef<AbortController | null>(null)
  const nextManual = useRef(0)
  const nextSpan = useRef(0)

  function open(file: File) {
    if (!ACCEPTED.includes(file.type)) return setError('PNG, JPEG, WebP 이미지만 넣을 수 있습니다.')
    if (file.size > MAX_BYTES) return setError('이미지가 너무 큽니다 (최대 15MB).')
    if (labeling && dirty.current && !confirm('내보내지 않은 라벨이 있습니다. 버리고 새 이미지를 열까요?')) return
    setImage({ file, url: URL.createObjectURL(file) })
    setSize(null)
    setBoxes([]) // 새 이미지면 수동 추가 박스도 비운다
    setPicked([])
    setMeta((m) => ({ ...m, file: file.name, screenKind: '', conditions: [] })) // 작성자는 이미지가 바뀌어도 그대로
    dirty.current = false
    if (!BLIND) run(file, preset)
  }

  // 탐지 요청. 응답이 오면 서버 박스를 새 결과로 바꾸고 수동 추가 박스는 남긴다
  async function run(file: File, p: Preset) {
    pending.current?.abort() // 앞 요청의 응답이 늦게 와서 새 결과를 덮어쓰는 것을 막는다
    const ctrl = (pending.current = new AbortController())
    setSelected(null)
    setError(null)
    setLatency(null)
    setLoading(true)
    try {
      const t0 = performance.now()
      const res = await detect(file, p, ctrl.signal)
      if (!ctrl.signal.aborted) {
        setBoxes((bs) => replaceServerBoxes(bs, fromResponse(res.boxes)))
        // 왕복 = 업로드 + 서버 처리 + 응답 받기. 사용자가 실제로 기다린 시간이다
        setLatency({ ...res.latency_ms, roundtrip: performance.now() - t0 })
      }
    } catch (e) {
      if (!ctrl.signal.aborted) setError(e instanceof Error ? e.message : String(e))
    } finally {
      if (pending.current === ctrl) setLoading(false)
    }
  }

  // 프리셋을 바꾸면 같은 이미지로 바로 다시 탐지한다
  function changePreset(p: Preset) {
    setPreset(p)
    if (image && !BLIND) run(image.file, p)
  }

  // 이미지를 바꾸면 이전 object URL을 해제한다
  useEffect(() => () => { if (image) URL.revokeObjectURL(image.url) }, [image])

  // 붙여넣기(Ctrl+V)와 드래그 앤 드롭은 화면 어디서나 받는다
  useEffect(() => {
    const onPaste = (e: ClipboardEvent) => {
      if ((e.target as HTMLElement).matches?.('input, textarea')) return // 라벨 값 입력칸에 붙여넣는 중
      const file = e.clipboardData?.files[0]
      if (file) open(file)
    }
    const onDragOver = (e: DragEvent) => {
      e.preventDefault()
      if (e.dataTransfer?.types.includes('Files')) setDragging(true)
    }
    const onDragLeave = (e: DragEvent) => {
      if (!e.relatedTarget) setDragging(false) // 창 밖으로 나갔을 때만 (안쪽 요소 사이 이동은 무시)
    }
    const onDrop = (e: DragEvent) => {
      e.preventDefault()
      setDragging(false)
      const file = e.dataTransfer?.files[0]
      if (file) open(file)
    }
    window.addEventListener('paste', onPaste)
    window.addEventListener('dragover', onDragOver)
    window.addEventListener('dragleave', onDragLeave)
    window.addEventListener('drop', onDrop)
    return () => {
      window.removeEventListener('paste', onPaste)
      window.removeEventListener('dragover', onDragOver)
      window.removeEventListener('dragleave', onDragLeave)
      window.removeEventListener('drop', onDrop)
    }
  })

  // 라벨을 적다가 탭을 닫으면 물어본다
  useEffect(() => {
    if (!labeling) return
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      if (dirty.current) e.preventDefault()
    }
    window.addEventListener('beforeunload', onBeforeUnload)
    return () => window.removeEventListener('beforeunload', onBeforeUnload)
  }, [labeling])

  // 사용자가 박스를 고치는 모든 경로 — 서버 응답으로 바뀌는 것(run)과 구분해 dirty를 남긴다
  const edit = (fn: (bs: Box[]) => Box[]) => {
    dirty.current = true
    setBoxes(fn)
  }
  const select = (id: string | null) => {
    setPicked([])
    setSelected(id)
  }
  const toggle = (id: string) => edit((bs) => toggleSpan(bs, id))
  const remove = (id: string) => {
    edit((bs) => bs.filter((b) => b.id !== id))
    setPicked((p) => p.filter((x) => x !== id))
    if (selected === id) setSelected(null)
  }
  // 내보내기: 켜진 박스만 단색으로 칠한 새 PNG. 탐지 중에는 막는다 — 박스가 오기 전에 저장하면 그대로 새어 나간다
  const masked = boxes.filter((b) => b.masked).length
  const canExport = image !== null && !loading
  const done = (what: string) => {
    setNotice(`${what} (박스 ${masked}개 가림)`)
    setTimeout(() => setNotice(null), 3000)
  }
  async function save() {
    if (!image) return
    try {
      download(await renderMasked(image.file, boxes, color), `${image.file.name.replace(/\.[^.]+$/, '')}_masked.png`)
      done('PNG로 저장했습니다')
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }
  async function copy() {
    if (!image) return
    try {
      // Blob 대신 Promise를 넘겨야 Safari에서도 클릭 직후(사용자 동작)로 인정된다
      await navigator.clipboard.write([new ClipboardItem({ 'image/png': renderMasked(image.file, boxes, color) })])
      done('클립보드에 복사했습니다')
    } catch (e) {
      setError(`클립보드에 복사하지 못했습니다: ${e instanceof Error ? e.message : String(e)}`)
    }
  }

  const update = (id: string, patch: Partial<Box>) => edit((bs) => bs.map((b) => (b.id === id ? { ...b, ...patch } : b)))
  const reshape = (id: string, box: Rect) => update(id, { box })
  const add = (box: Rect) => {
    const id = `m${nextManual.current++}`
    edit((bs) => [...bs, manualBox(id, box)])
    select(id)
  }

  // 목록 줄 클릭: 라벨링 모드에서 Ctrl·Shift+클릭이면 여러 줄을 고른다(같은 스팬으로 묶기용)
  function pick(id: string, multi: boolean) {
    if (!labeling || !multi) return select(id)
    setPicked((p) => {
      const base = p.length ? p : selected ? [selected] : []
      return base.includes(id) ? base.filter((x) => x !== id) : [...base, id]
    })
    setSelected(id)
  }
  const link = () => {
    edit((bs) => linkSpans(bs, picked))
    setPicked([])
  }
  const selectedBox = boxes.find((b) => b.id === selected)
  const canUnlink = !!selectedBox && boxes.some((b) => b.id !== selectedBox.id && b.spanId === selectedBox.spanId)
  const unlink = () => {
    if (selectedBox) edit((bs) => unlinkBox(bs, selectedBox.id, `x${nextSpan.current++}`))
  }

  function exportLabels() {
    if (!image || !size) return
    const missing = problems(boxes, meta)
    if (missing.length) return setError(`라벨을 내보내려면 채워 주세요: ${missing.join(' · ')}`)
    setError(null)
    const json = JSON.stringify(buildAnnotation(boxes, meta, size), null, 2) + '\n'
    download(new Blob([json], { type: 'application/json' }), `${meta.file.trim().replace(/\.[^.]+$/, '')}.json`)
    dirty.current = false
    setNotice(`라벨 JSON을 저장했습니다 (박스 ${boxes.length}개)`)
    setTimeout(() => setNotice(null), 3000)
  }

  // 키보드: Delete 삭제, Esc 선택 해제, 방향키 1px 이동(Shift 10px), Space 켜고 끄기
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement
      if (t.matches('input:not([type=checkbox]), textarea, select, [contenteditable]')) return // 글자 입력 중
      if (e.key === 'Escape') return select(null)
      const box = boxes.find((b) => b.id === selected)
      if (!box) return
      if (e.key === 'Delete') {
        remove(box.id)
      } else if (e.key === ' ' && !labeling) {
        if (t.matches('button, input')) return // 포커스된 버튼·체크박스는 브라우저가 Space로 누른다
        toggle(box.id)
      } else if (e.key in ARROWS && size) {
        const [dx, dy] = ARROWS[e.key].map((v) => (e.shiftKey ? v * 10 : v))
        reshape(box.id, moveBy(box.box, dx, dy, size))
      } else {
        return
      }
      e.preventDefault() // Space·방향키로 화면이 스크롤되지 않게
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  })

  return (
    // 끌기를 취소하면 dragleave가 안 오는 경우가 있다 — 그다음 마우스 움직임에서 표시를 끈다
    <div className="app" onPointerMove={dragging ? () => setDragging(false) : undefined}>
      <header className="bar">
        <div className="brand">
          <Logo />
          <h1>픽셀클린</h1>
        </div>
        <button className="button" onClick={() => fileInput.current?.click()}>
          이미지 선택
        </button>
        <input
          ref={fileInput}
          type="file"
          accept={ACCEPTED.join(',')}
          hidden
          onChange={(e) => {
            const file = e.target.files?.[0]
            if (file) open(file)
            e.target.value = '' // 같은 파일을 다시 골라도 change가 나게
          }}
        />
        <label className="preset">
          민감도
          <select value={preset} onChange={(e) => changePreset(e.target.value as Preset)}>
            {PRESETS.map((p) => (
              <option key={p.id} value={p.id}>
                {p.label}
              </option>
            ))}
          </select>
          <small>{PRESETS.find((p) => p.id === preset)?.hint}</small>
        </label>
        <button
          className={`button toggle${labeling ? ' on' : ''}`}
          aria-pressed={labeling}
          title="평가셋 정답 만들기: 박스마다 타입·값을 적고 라벨 JSON으로 내보낸다"
          onClick={() => {
            setLabeling((v) => !v)
            setPicked([])
          }}
        >
          라벨링 모드
        </button>
        <span className="spacer" />
        {notice && <span className="notice" role="status">{notice}</span>}
        <div className="export">
          <div className="colors" role="radiogroup" aria-label="가림 색">
            <span>가림 색</span>
            {MASK_COLORS.map((c) => (
              <label key={c.value} title={c.label}>
                <input type="radio" name="mask-color" checked={color === c.value} onChange={() => setColor(c.value)} aria-label={c.label} />
                <span className="swatch" style={{ background: c.value }} />
              </label>
            ))}
          </div>
          <button className="button" disabled={!canExport} onClick={save} title={loading ? '탐지가 끝난 뒤 저장할 수 있습니다' : undefined}>
            PNG 저장
          </button>
          <button className="button primary" disabled={!canExport} onClick={copy} title={loading ? '탐지가 끝난 뒤 복사할 수 있습니다' : undefined}>
            클립보드 복사
          </button>
        </div>
      </header>
      {error && (
        <div className="error" role="alert">
          <span>{error}</span>
          <button className="icon-button" aria-label="오류 닫기" onClick={() => setError(null)}>
            ×
          </button>
        </div>
      )}
      {image ? (
        <main className="workspace">
          <Viewer
            key={image.url}
            url={image.url}
            size={size}
            boxes={boxes}
            selected={selected}
            loading={loading}
            labeling={labeling}
            onLoad={setSize}
            onBoxClick={(id) => {
              if (!labeling) toggle(id) // 라벨링 모드에서 클릭은 선택만
              select(id)
            }}
            onSelect={select}
            onChange={reshape}
            onAdd={add}
          />
          <BoxList
            boxes={boxes}
            selected={selected}
            picked={picked}
            loading={loading}
            labeling={labeling}
            latency={latency}
            panel={
              <LabelPanel
                meta={meta}
                picked={picked.length}
                canUnlink={canUnlink}
                onMeta={(m) => {
                  dirty.current = true
                  setMeta(m)
                }}
                onLink={link}
                onUnlink={unlink}
                onExport={exportLabels}
              />
            }
            onSelect={pick}
            onToggle={toggle}
            onDelete={remove}
            onSetAll={(to) => edit((bs) => setAll(bs, to))}
            onType={(id, type) => update(id, { type })}
            onText={(id, text) => update(id, { text })}
          />
        </main>
      ) : (
        <div className="dropzone">
          <div className="dropzone-card">
            <Logo size={44} />
            <h2>스크린샷을 붙여넣으세요</h2>
            <p>
              <kbd>Ctrl</kbd> + <kbd>V</kbd> (Mac은 <kbd>⌘</kbd> + <kbd>V</kbd>)로 붙여넣거나, 이미지 파일을 이 창에 끌어다 놓으세요.
            </p>
            <button className="button primary" onClick={() => fileInput.current?.click()}>
              이미지 선택
            </button>
            <small>PNG · JPEG · WebP, 15MB 이하</small>
            <p className="privacy">이미지는 어디에도 저장하지 않습니다. 로컬 탐지 서버로만 보내고, 결과는 이 탭의 메모리에만 둡니다.</p>
          </div>
        </div>
      )}
      {dragging && <div className="drop-overlay">놓으면 바로 검사합니다</div>}
    </div>
  )
}

// 스크린샷 속 한 줄을 단색 막대로 가린 모양
function Logo({ size = 22 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true">
      <rect x="2.5" y="3.5" width="19" height="17" rx="3" fill="none" stroke="currentColor" strokeWidth="1.6" />
      <rect x="6" y="7.6" width="7" height="1.8" rx="0.9" fill="currentColor" opacity="0.5" />
      <rect x="6" y="11.2" width="12" height="3.4" rx="0.6" fill="var(--accent)" />
      <rect x="6" y="16.4" width="9" height="1.8" rx="0.9" fill="currentColor" opacity="0.5" />
    </svg>
  )
}
