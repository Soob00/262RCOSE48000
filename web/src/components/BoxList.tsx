import { useEffect, useRef } from 'react'
import type { ReviewBox } from '../types'
import { formatConfidence, groupColor, sourceLabel, typeLabel } from '../lib/boxes'

interface Props {
  boxes: readonly ReviewBox[]
  selectedId: string | null
  onSelect: (id: string) => void
  onToggle: (id: string) => void
  onDelete: (id: string) => void
}

export function BoxList({ boxes, selectedId, onSelect, onToggle, onDelete }: Props) {
  const selectedRef = useRef<HTMLLIElement>(null)

  useEffect(() => {
    selectedRef.current?.scrollIntoView({ block: 'nearest' })
  }, [selectedId])

  if (boxes.length === 0) {
    return <p className="muted list-empty">표시할 박스가 없습니다. 이미지의 빈 영역을 드래그해 직접 추가할 수 있습니다.</p>
  }

  return (
    <ul className="box-list">
      {boxes.map((box, i) => {
        const selected = box.id === selectedId
        return (
          <li
            key={box.id}
            ref={selected ? selectedRef : undefined}
            className={`box-row${selected ? ' is-selected' : ''}`}
            onClick={() => onSelect(box.id)}
          >
            <input
              type="checkbox"
              checked={box.masked}
              aria-label={`${i + 1}번 ${typeLabel(box.type)} 마스킹`}
              onClick={(e) => e.stopPropagation()}
              onChange={() => {
                onSelect(box.id)
                onToggle(box.id)
              }}
            />
            <span className="dot" style={{ background: groupColor(box.type) }} aria-hidden="true" />
            <span className="box-type" title={box.type}>
              {typeLabel(box.type)}
            </span>
            <span className="box-conf">{formatConfidence(box.confidence)}</span>
            <span className="badge">{sourceLabel(box.source)}</span>
            <button
              type="button"
              className="icon-btn"
              title="박스 삭제"
              aria-label={`${i + 1}번 박스 삭제`}
              onClick={(e) => {
                e.stopPropagation()
                onDelete(box.id)
              }}
            >
              ×
            </button>
          </li>
        )
      })}
    </ul>
  )
}
