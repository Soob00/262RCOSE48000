import { CONDITIONS, SCREEN_KINDS, type ScreenMeta } from './annotation.ts'

interface Props {
  meta: ScreenMeta
  picked: number // Ctrl·Shift+클릭으로 고른 줄 수
  canUnlink: boolean // 선택된 박스가 다른 줄과 묶여 있나
  onMeta: (meta: ScreenMeta) => void
  onLink: () => void
  onUnlink: () => void
  onExport: () => void
}

// 라벨링 모드의 화면 단위 정보와 내보내기 (평가셋 정답 JSON, docs/contracts.md 6절)
export default function LabelPanel({ meta, picked, canUnlink, onMeta, onLink, onUnlink, onExport }: Props) {
  const set = (patch: Partial<ScreenMeta>) => onMeta({ ...meta, ...patch })
  return (
    <section className="label-panel" aria-label="라벨링">
      <div className="field">
        <label htmlFor="lp-file">파일명</label>
        <input id="lp-file" value={meta.file} placeholder="예: chat_012.png" onChange={(e) => set({ file: e.target.value })} />
      </div>
      <div className="field-row">
        <div className="field">
          <label htmlFor="lp-kind">화면 종류</label>
          <select id="lp-kind" value={meta.screenKind} onChange={(e) => set({ screenKind: e.target.value })}>
            <option value="" disabled>
              선택
            </option>
            {SCREEN_KINDS.map((k) => (
              <option key={k.id} value={k.id}>
                {k.label}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="lp-annotator">작성자</label>
          <input id="lp-annotator" value={meta.annotator} placeholder="예: A" onChange={(e) => set({ annotator: e.target.value })} />
        </div>
      </div>
      <fieldset className="conditions">
        <legend>조건</legend>
        {CONDITIONS.map((c) => (
          <label key={c.id}>
            <input
              type="checkbox"
              checked={meta.conditions.includes(c.id)}
              onChange={(e) =>
                set({ conditions: e.target.checked ? [...meta.conditions, c.id] : meta.conditions.filter((x) => x !== c.id) })
              }
            />
            {c.label}
          </label>
        ))}
      </fieldset>
      <div className="link-bar">
        <span>{picked >= 2 ? `${picked}줄 선택됨` : 'Ctrl·Shift+클릭: 여러 줄 선택'}</span>
        <button className="button" disabled={picked < 2} onClick={onLink}>
          같은 스팬으로
        </button>
        <button className="button" disabled={!canUnlink} onClick={onUnlink}>
          묶음에서 빼기
        </button>
      </div>
      <button className="button primary block" onClick={onExport}>
        라벨 JSON 내보내기
      </button>
    </section>
  )
}
