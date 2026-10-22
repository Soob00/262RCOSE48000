import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { ChangeEvent, DragEvent as ReactDragEvent } from 'react'
import { BoxList } from './components/BoxList'
import { ReviewCanvas } from './components/ReviewCanvas'
import { ApiError, detect } from './lib/api'
import {
  createManualBox,
  GROUP_INFO,
  isManual,
  MASK_COLORS,
  MODE_LABEL,
  PRESET_LABEL,
  toReviewBoxes,
} from './lib/boxes'
import { moveRectWithin, type Rect } from './lib/coords'
import { canCopyImage, copyBlobToClipboard, downloadBlob, exportFilename, exportMaskedPng } from './lib/exportImage'
import { MODES, PRESETS, type BoxGroup, type LatencyMs, type LoadedImage, type Mode, type Preset, type ReviewBox } from './types'

const ACCEPTED_TYPES: Record<string, string> = {
  'image/png': 'png',
  'image/jpeg': 'jpg',
  'image/webp': 'webp',
}
const MAX_FILE_BYTES = 25 * 1024 * 1024

type Status = 'idle' | 'loading' | 'done' | 'error'

interface Notice {
  kind: 'ok' | 'warn' | 'error'
  text: string
}

interface Timing {
  latency: LatencyMs
  roundTripMs: number
}

function formatMs(v: number | null): string {
  return v === null ? '—' : `${Math.round(v)} ms`
}

function isAbort(err: unknown): boolean {
  return err instanceof DOMException && err.name === 'AbortError'
}

function imageFromDataTransfer(dt: DataTransfer | null): File | null {
  if (!dt) return null
  for (const item of Array.from(dt.items)) {
    if (item.kind === 'file' && item.type.startsWith('image/')) {
      const file = item.getAsFile()
      if (file) return file
    }
  }
  for (const file of Array.from(dt.files)) {
    if (file.type.startsWith('image/')) return file
  }
  return null
}

function isTextEditingTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false
  if (target.isContentEditable) return true
  if (target instanceof HTMLTextAreaElement || target instanceof HTMLSelectElement) return true
  return target instanceof HTMLInputElement && target.type !== 'checkbox' && target.type !== 'radio'
}

export default function App() {
  const [image, setImage] = useState<LoadedImage | null>(null)
  const [boxes, setBoxes] = useState<ReviewBox[]>([])
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [preset, setPreset] = useState<Preset>('balanced')
  const [mode, setMode] = useState<Mode>('full')
  const [maskColor, setMaskColor] = useState<string>(MASK_COLORS[0].value)
  const [status, setStatus] = useState<Status>('idle')
  const [error, setError] = useState<string | null>(null)
  const [timing, setTiming] = useState<Timing | null>(null)
  const [notice, setNotice] = useState<Notice | null>(null)
  const [dragOver, setDragOver] = useState(false)
  const [busyExport, setBusyExport] = useState(false)

  const fileInputRef = useRef<HTMLInputElement>(null)
  const abortRef = useRef<AbortController | null>(null)
  const loadSeqRef = useRef(0)
  const dragDepthRef = useRef(0)
  // 최신 설정값을 비동기 콜백에서 참조하기 위한 ref
  const settingsRef = useRef({ preset, mode })
  settingsRef.current = { preset, mode }

  const runDetect = useCallback(async (img: LoadedImage, p: Preset, m: Mode) => {
    abortRef.current?.abort()
    const ac = new AbortController()
    abortRef.current = ac
    setStatus('loading')
    setError(null)
    try {
      const { response, roundTripMs } = await detect(img.blob, img.filename, p, m, ac.signal)
      if (ac.signal.aborted) return
      const detected = toReviewBoxes(response.boxes, img, response.image_size)
      // 재탐지 시 사용자가 직접 추가한 박스는 유지한다.
      setBoxes((prev) => [...detected, ...prev.filter(isManual)])
      setTiming({ latency: response.latency_ms, roundTripMs })
      setStatus('done')
      const size = response.image_size
      if (size && (size[0] !== img.width || size[1] !== img.height)) {
        setNotice({ kind: 'warn', text: '서버가 보고한 이미지 크기가 달라 박스 좌표를 비율로 보정했습니다. 위치를 꼭 확인하세요.' })
      }
    } catch (err) {
      if (isAbort(err) || ac.signal.aborted) return
      // 재탐지 실패 시 이전 설정의 탐지 결과가 남아 있으면 오해를 부르므로 제거한다.
      setBoxes((prev) => prev.filter(isManual))
      setTiming(null)
      setStatus('error')
      setError(err instanceof ApiError ? err.message : '탐지 요청 중 알 수 없는 오류가 발생했습니다.')
    }
  }, [])

  const handleImageInput = useCallback(
    async (file: Blob) => {
      const ext = ACCEPTED_TYPES[file.type]
      if (!ext) {
        setNotice({ kind: 'error', text: '지원하지 않는 형식입니다. PNG, JPEG, WebP 이미지만 사용할 수 있습니다.' })
        return
      }
      if (file.size > MAX_FILE_BYTES) {
        setNotice({ kind: 'error', text: '이미지가 너무 큽니다. (최대 25MB)' })
        return
      }
      const seq = ++loadSeqRef.current
      let bitmap: ImageBitmap
      try {
        bitmap = await createImageBitmap(file)
      } catch {
        if (seq === loadSeqRef.current) setNotice({ kind: 'error', text: '이미지를 열 수 없습니다. 파일이 손상되었을 수 있습니다.' })
        return
      }
      if (seq !== loadSeqRef.current) return
      // 원본 파일명은 서버로 보내지 않는다.
      const img: LoadedImage = { bitmap, width: bitmap.width, height: bitmap.height, blob: file, filename: `image.${ext}` }
      setImage(img)
      setBoxes([])
      setSelectedId(null)
      setTiming(null)
      setNotice(null)
      void runDetect(img, settingsRef.current.preset, settingsRef.current.mode)
    },
    [runDetect],
  )

  // 페이지 어디서든 붙여넣기
  useEffect(() => {
    const onPaste = (e: ClipboardEvent) => {
      const file = imageFromDataTransfer(e.clipboardData)
      if (!file) return
      e.preventDefault()
      void handleImageInput(file)
    }
    window.addEventListener('paste', onPaste)
    return () => window.removeEventListener('paste', onPaste)
  }, [handleImageInput])

  // 언마운트 시 진행 중인 요청 취소
  useEffect(() => () => abortRef.current?.abort(), [])

  // 알림 자동 닫기
  useEffect(() => {
    if (!notice || notice.kind === 'warn') return
    const t = window.setTimeout(() => setNotice(null), 5000)
    return () => window.clearTimeout(t)
  }, [notice])

  const deleteBox = useCallback((id: string) => {
    setBoxes((prev) => prev.filter((b) => b.id !== id))
    setSelectedId((cur) => (cur === id ? null : cur))
  }, [])

  const toggleBox = useCallback((id: string) => {
    setBoxes((prev) => prev.map((b) => (b.id === id ? { ...b, masked: !b.masked } : b)))
  }, [])

  const changeRect = useCallback((id: string, rect: Rect) => {
    setBoxes((prev) => prev.map((b) => (b.id === id ? { ...b, rect } : b)))
  }, [])

  const createBox = useCallback((rect: Rect) => {
    const box = createManualBox(rect)
    setBoxes((prev) => [...prev, box])
    setSelectedId(box.id)
  }, [])

  // 키보드: Delete/Backspace 삭제, Esc 선택 해제, 방향키 미세 이동
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (!selectedId || !image || isTextEditingTarget(e.target)) return
      if (e.key === 'Delete' || e.key === 'Backspace') {
        e.preventDefault()
        deleteBox(selectedId)
      } else if (e.key === 'Escape') {
        setSelectedId(null)
      } else if (e.key.startsWith('Arrow')) {
        e.preventDefault()
        const step = e.shiftKey ? 10 : 1
        const dx = e.key === 'ArrowLeft' ? -step : e.key === 'ArrowRight' ? step : 0
        const dy = e.key === 'ArrowUp' ? -step : e.key === 'ArrowDown' ? step : 0
        setBoxes((prev) => prev.map((b) => (b.id === selectedId ? { ...b, rect: moveRectWithin(b.rect, dx, dy, image) } : b)))
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [selectedId, image, deleteBox])

  const onPresetChange = (e: ChangeEvent<HTMLSelectElement>) => {
    const next = e.target.value as Preset
    setPreset(next)
    if (image) void runDetect(image, next, mode)
  }

  const onModeChange = (e: ChangeEvent<HTMLSelectElement>) => {
    const next = e.target.value as Mode
    setMode(next)
    if (image) void runDetect(image, preset, next)
  }

  const onFileChange = (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    e.target.value = '' // 같은 파일을 다시 선택할 수 있도록 초기화
    if (file) void handleImageInput(file)
  }

  const onDragEnter = (e: ReactDragEvent) => {
    if (!e.dataTransfer.types.includes('Files')) return
    e.preventDefault()
    dragDepthRef.current += 1
    setDragOver(true)
  }
  const onDragOver = (e: ReactDragEvent) => {
    if (!e.dataTransfer.types.includes('Files')) return
    e.preventDefault()
    e.dataTransfer.dropEffect = 'copy'
  }
  const onDragLeave = (e: ReactDragEvent) => {
    if (!e.dataTransfer.types.includes('Files')) return
    dragDepthRef.current = Math.max(0, dragDepthRef.current - 1)
    if (dragDepthRef.current === 0) setDragOver(false)
  }
  const onDrop = (e: ReactDragEvent) => {
    if (!e.dataTransfer.types.includes('Files')) return
    e.preventDefault()
    dragDepthRef.current = 0
    setDragOver(false)
    const file = imageFromDataTransfer(e.dataTransfer)
    if (file) void handleImageInput(file)
    else setNotice({ kind: 'error', text: '이미지 파일만 놓을 수 있습니다.' })
  }

  const clearAll = () => {
    abortRef.current?.abort()
    loadSeqRef.current += 1
    setImage(null)
    setBoxes([])
    setSelectedId(null)
    setTiming(null)
    setError(null)
    setNotice(null)
    setStatus('idle')
  }

  const maskedCount = useMemo(() => boxes.filter((b) => b.masked).length, [boxes])
  const canExport = image !== null && status !== 'loading' && !busyExport

  const handleDownload = async () => {
    if (!image) return
    setBusyExport(true)
    try {
      const blob = await exportMaskedPng(image, boxes, maskColor)
      downloadBlob(blob, exportFilename())
      setNotice({ kind: 'ok', text: `마스크 ${maskedCount}개를 적용한 PNG를 저장했습니다.` })
    } catch (err) {
      setNotice({ kind: 'error', text: err instanceof Error ? err.message : '내보내기에 실패했습니다.' })
    } finally {
      setBusyExport(false)
    }
  }

  const handleCopy = async () => {
    if (!image) return
    setBusyExport(true)
    try {
      await copyBlobToClipboard(exportMaskedPng(image, boxes, maskColor))
      setNotice({ kind: 'ok', text: `마스크 ${maskedCount}개를 적용한 이미지를 클립보드에 복사했습니다.` })
    } catch (err) {
      setNotice({ kind: 'error', text: err instanceof Error && err.message ? `복사 실패: ${err.message}` : '클립보드 복사에 실패했습니다.' })
    } finally {
      setBusyExport(false)
    }
  }

  const setAllMasked = (masked: boolean) => setBoxes((prev) => prev.map((b) => ({ ...b, masked })))
  const resetMasked = () => setBoxes((prev) => prev.map((b) => ({ ...b, masked: b.maskedByDefault })))

  const legendGroups: BoxGroup[] = ['secret', 'pii', 'aux', 'manual']

  return (
    <div className="app" onDragEnter={onDragEnter} onDragOver={onDragOver} onDragLeave={onDragLeave} onDrop={onDrop}>
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true" />
          <h1>픽셀클린</h1>
          <span className="brand-sub">스크린샷 속 시크릿·개인정보 마스킹</span>
        </div>

        <div className="controls">
          <label className="field">
            <span>민감도</span>
            <select value={preset} onChange={onPresetChange}>
              {PRESETS.map((p) => (
                <option key={p} value={p}>
                  {PRESET_LABEL[p]}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>탐지 모드</span>
            <select value={mode} onChange={onModeChange}>
              {MODES.map((m) => (
                <option key={m} value={m}>
                  {MODE_LABEL[m]}
                </option>
              ))}
            </select>
          </label>
          <div className="field" role="radiogroup" aria-label="마스크 색상">
            <span>마스크 색</span>
            <div className="swatches">
              {MASK_COLORS.map((c) => (
                <button
                  key={c.id}
                  type="button"
                  role="radio"
                  aria-checked={maskColor === c.value}
                  aria-label={c.label}
                  title={c.label}
                  className={`swatch${maskColor === c.value ? ' is-active' : ''}`}
                  style={{ background: c.value }}
                  onClick={() => setMaskColor(c.value)}
                />
              ))}
            </div>
          </div>
        </div>

        <div className="actions">
          <button type="button" className="btn" onClick={() => fileInputRef.current?.click()}>
            파일 열기
          </button>
          <button type="button" className="btn btn-primary" disabled={!canExport} onClick={handleDownload}>
            PNG 다운로드
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={!canExport || !canCopyImage()}
            title={canCopyImage() ? undefined : '이 브라우저/환경에서는 이미지 복사를 지원하지 않습니다.'}
            onClick={handleCopy}
          >
            클립보드에 복사
          </button>
          <button type="button" className="btn btn-ghost" disabled={!image} onClick={clearAll}>
            지우기
          </button>
          <input ref={fileInputRef} type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={onFileChange} />
        </div>
      </header>

      <main className="workspace">
        <section className="stage" aria-label="이미지 검토 영역">
          {image ? (
            <>
              <ReviewCanvas
                image={image}
                boxes={boxes}
                selectedId={selectedId}
                maskColor={maskColor}
                onSelect={setSelectedId}
                onToggle={toggleBox}
                onRectChange={changeRect}
                onCreate={createBox}
              />
              {status === 'loading' && (
                <div className="stage-status" role="status">
                  <span className="spinner" aria-hidden="true" />
                  민감 정보를 탐지하는 중…
                </div>
              )}
            </>
          ) : (
            <button type="button" className="dropzone" onClick={() => fileInputRef.current?.click()}>
              <strong>스크린샷을 붙여넣으세요 (Ctrl+V)</strong>
              <span>또는 이미지를 여기에 끌어다 놓거나, 클릭해서 파일을 선택하세요.</span>
              <span className="muted">PNG · JPEG · WebP / 이미지는 저장되지 않으며 탐지 서버로만 전송됩니다.</span>
            </button>
          )}
          {dragOver && <div className="drop-overlay">여기에 놓아 이미지 열기</div>}
        </section>

        <aside className="sidebar">
          {status === 'error' && error && (
            <div className="alert alert-error" role="alert">
              <strong>탐지 실패</strong>
              <p>{error}</p>
              <p className="muted">자동 탐지 결과가 없습니다. 수동으로 박스를 추가해 마스킹할 수는 있습니다.</p>
              {image && (
                <button type="button" className="btn btn-small" onClick={() => void runDetect(image, preset, mode)}>
                  다시 시도
                </button>
              )}
            </div>
          )}
          {notice && (
            <div className={`alert alert-${notice.kind}`} role="status">
              <p>{notice.text}</p>
              <button type="button" className="icon-btn" aria-label="알림 닫기" onClick={() => setNotice(null)}>
                ×
              </button>
            </div>
          )}

          <section className="panel">
            <h2>처리 시간</h2>
            <dl className="timing">
              <div>
                <dt>OCR</dt>
                <dd>{status === 'loading' ? '…' : formatMs(timing?.latency.ocr ?? null)}</dd>
              </div>
              <div>
                <dt>탐지</dt>
                <dd>{status === 'loading' ? '…' : formatMs(timing?.latency.detect ?? null)}</dd>
              </div>
              <div>
                <dt>서버 합계</dt>
                <dd>{status === 'loading' ? '…' : formatMs(timing?.latency.total ?? null)}</dd>
              </div>
              <div>
                <dt>왕복(측정)</dt>
                <dd>{status === 'loading' ? '…' : formatMs(timing?.roundTripMs ?? null)}</dd>
              </div>
            </dl>
            {image && (
              <p className="muted small">
                원본 {image.width} × {image.height}px
              </p>
            )}
          </section>

          <section className="panel panel-grow">
            <div className="panel-head">
              <h2>
                탐지 박스 <span className="count">마스킹 {maskedCount} / 전체 {boxes.length}</span>
              </h2>
              <div className="bulk">
                <button type="button" className="btn btn-small" disabled={boxes.length === 0} onClick={() => setAllMasked(true)}>
                  모두 마스킹
                </button>
                <button type="button" className="btn btn-small" disabled={boxes.length === 0} onClick={() => setAllMasked(false)}>
                  모두 해제
                </button>
                <button type="button" className="btn btn-small" disabled={boxes.length === 0} onClick={resetMasked}>
                  기본값
                </button>
              </div>
            </div>
            <BoxList boxes={boxes} selectedId={selectedId} onSelect={setSelectedId} onToggle={toggleBox} onDelete={deleteBox} />
          </section>

          <section className="panel">
            <ul className="legend">
              {legendGroups.map((g) => (
                <li key={g}>
                  <span className="dot" style={{ background: GROUP_INFO[g].color }} aria-hidden="true" />
                  {GROUP_INFO[g].label}
                </li>
              ))}
            </ul>
            <p className="muted small">
              박스 클릭: 마스킹 전환 · 빈 영역 드래그: 박스 추가 · 모서리 핸들: 크기 조절 · 드래그: 이동 · Delete/Backspace: 삭제 · 방향키: 1px 이동
            </p>
            <p className="muted small">마스크는 복원이 불가능한 불투명 단색으로만 적용되며, 내보낸 PNG는 원본 파일과 무관하게 새로 인코딩됩니다.</p>
          </section>
        </aside>
      </main>
    </div>
  )
}
