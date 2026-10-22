import { useEffect } from 'react'
import type { LatencyMs } from './api.ts'
import { type Box, byPosition } from './boxes.ts'
import { typeInfo } from './taxonomy.ts'

const SOURCE_LABEL = { rule: '규칙', model: '모델', both: '규칙+모델', manual: '수동' }
const TARGET_MS = 2000 // KPI: E2E 2초 이내
const ms = (v: number) => (v >= 1000 ? `${(v / 1000).toFixed(2)}초` : `${Math.round(v)}ms`)

interface Props {
  boxes: Box[]
  selected: string | null
  loading: boolean
  latency: (LatencyMs & { roundtrip: number }) | null
  onSelect: (id: string) => void
  onToggle: (id: string) => void
  onDelete: (id: string) => void
  onSetAll: (to: 'on' | 'off' | 'default') => void
}

// 가려질 글자 자체는 절대 보여 주지 않는다 — 타입·신뢰도·출처만
export default function BoxList({ boxes, selected, loading, latency, onSelect, onToggle, onDelete, onSetAll }: Props) {
  const lines = new Map<string, number>()
  for (const b of boxes) lines.set(b.spanId, (lines.get(b.spanId) ?? 0) + 1)
  const rows = [...boxes].sort(byPosition)

  // 화면에서 박스를 고르면 목록이 그 줄로 스크롤된다
  useEffect(() => {
    if (selected) document.getElementById(`row-${selected}`)?.scrollIntoView({ block: 'nearest' })
  }, [selected])

  return (
    <aside className="list">
      <div className="list-head">
        <div className="list-title">
          <h2>박스 {boxes.length}개</h2>
          <span>가림 {boxes.filter((b) => b.masked).length}개</span>
        </div>
        {latency && (
          <p
            className={`latency${latency.roundtrip > TARGET_MS ? ' slow' : ''}`}
            title="왕복: 요청을 보내고 결과를 받기까지(업로드 포함). 서버: 백엔드가 잰 OCR + 탐지. 목표는 2초 이내"
          >
            왕복 {ms(latency.roundtrip)}
            {latency.roundtrip > TARGET_MS && ' (2초 초과)'} · 서버 {ms(latency.total)} (OCR {ms(latency.ocr)} + 탐지{' '}
            {ms(latency.detect)})
          </p>
        )}
        <div className="segmented" role="group" aria-label="한꺼번에 바꾸기">
          <button className="button" disabled={!boxes.length} onClick={() => onSetAll('on')}>
            전부 가리기
          </button>
          <button className="button" disabled={!boxes.length} onClick={() => onSetAll('off')}>
            전부 해제
          </button>
          <button className="button" disabled={!boxes.length} onClick={() => onSetAll('default')}>
            기본값으로
          </button>
        </div>
      </div>
      {rows.length === 0 ? (
        <p className="empty">
          {loading ? '탐지 중…' : '표시할 박스가 없습니다. 이미지의 빈 영역을 드래그해 직접 추가할 수 있습니다.'}
        </p>
      ) : (
        <ul>
          {rows.map((b) => {
            const info = typeInfo(b.type)
            const n = lines.get(b.spanId) ?? 1
            return (
              <li
                key={b.id}
                id={`row-${b.id}`}
                className={`${b.masked ? '' : 'off'}${b.id === selected ? ' selected' : ''}`}
                onClick={() => onSelect(b.id)}
              >
                <input type="checkbox" checked={b.masked} onChange={() => onToggle(b.id)} aria-label="내보낼 때 가리기" />
                <span className="dot" style={{ background: info.color }} />
                <span className="type" title={b.type}>
                  {info.label}
                </span>
                {b.confidence !== null && <span className="conf">{Math.round(b.confidence * 100)}%</span>}
                <span className={`badge${b.source === 'manual' ? ' manual' : ''}`}>{SOURCE_LABEL[b.source]}</span>
                {n > 1 && <span className="badge">{n}줄</span>}
                <button
                  className="icon-button remove"
                  aria-label="삭제"
                  onClick={(e) => {
                    e.stopPropagation()
                    onDelete(b.id)
                  }}
                >
                  ×
                </button>
              </li>
            )
          })}
        </ul>
      )}
      <footer className="keys">
        <p>클릭 켜고 끄기 · 빈 곳 드래그 추가 · 박스 드래그 이동 · 모서리 크기</p>
        <dl>
          <div>
            <dt><kbd>Space</kbd></dt>
            <dd>켜고 끄기</dd>
          </div>
          <div>
            <dt><kbd>Delete</kbd></dt>
            <dd>삭제</dd>
          </div>
          <div>
            <dt><kbd>Esc</kbd></dt>
            <dd>선택 해제</dd>
          </div>
          <div>
            <dt><kbd>←↑↓→</kbd></dt>
            <dd>
              이동 · <kbd>Shift</kbd> 10px
            </dd>
          </div>
        </dl>
      </footer>
    </aside>
  )
}
