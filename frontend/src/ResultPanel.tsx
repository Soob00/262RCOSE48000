import { useEffect, type ReactNode } from "react";
import { byPosition, type Box } from "./boxes.ts";
import { needsReviewBox } from "./photos.ts";
import { LABEL_GROUPS, typeInfo } from "./taxonomy.ts";
import { CategoryIcon } from "./CategoryIcon.tsx";
import type { LatencyMs } from "./api.ts";
import { Switch } from "./Controls.tsx";

const SOURCE = {
  rule: "룰 탐지",
  model: "AI 판별",
  both: "룰+AI",
  manual: "직접 추가",
};
export default function ResultPanel({
  boxes,
  selected,
  editing,
  latency,
  settings,
  reviewCount,
  onSelect,
  onToggle,
  onDelete,
  onType,
  onAll,
  onEdit,
  onAdd,
}: {
  boxes: Box[];
  selected: string | null;
  editing: boolean;
  latency: (LatencyMs & { roundtrip: number }) | null;
  settings: ReactNode;
  reviewCount: number;
  onSelect: (id: string) => void;
  onToggle: (id: string) => void;
  onDelete: (id: string) => void;
  onType: (id: string, type: string) => void;
  onAll: (to: "on" | "off") => void;
  onEdit: () => void;
  onAdd: () => void;
}) {
  // 줄바꿈된 항목은 한 줄만 불확실해도 전체 목록에서 확인이 필요하다.
  const spans = new Map<string, Box[]>();
  for (const box of [...boxes].sort(byPosition)) {
    const span = spans.get(box.spanId);
    if (span) span.push(box);
    else spans.set(box.spanId, [box]);
  }
  const rows = [...spans.values()];
  const active = boxes.find((b) => b.id === selected);
  const count = rows.filter(([b]) => b.masked).length;
  useEffect(() => {
    if (!editing && active)
      document
        .getElementById(`detection-${active.spanId}`)
        ?.scrollIntoView({ block: "nearest" });
  }, [active?.spanId, editing]);
  return (
    <aside className="side-panel" aria-label="탐지 결과">
      <section className="result-summary">
        <h2>
          <span className="scan-mark">⌗</span> {count}개 항목을 가렸습니다
        </h2>
        <p>
          자동 탐지가 놓친 곳이 없는지 저장하거나 복사하기 전에 확인해 주세요.
        </p>
        {reviewCount > 0 && (
          <div className="review-alert">
            <strong>작거나 흐린 글자 {reviewCount}곳</strong>
            <p>
              자동 탐지가 놓쳤을 수 있습니다. 점선 영역을 직접 확인해 주세요.
            </p>
            {!editing && (
              <button className="text-button" onClick={onEdit}>
                편집에서 확인하기 →
              </button>
            )}
          </div>
        )}
        {latency && (
          <details className="timing">
            <summary>처리 {(latency.roundtrip / 1000).toFixed(2)}초</summary>
            <p>
              OCR {(latency.ocr / 1000).toFixed(2)}초 · 룰+AI 판별{" "}
              {(latency.detect / 1000).toFixed(2)}초 · 왕복{" "}
              {(latency.roundtrip / 1000).toFixed(2)}초
            </p>
          </details>
        )}
      </section>
      {editing && active && (
        <BoxEditor
          active={active}
          onDelete={onDelete}
          onType={onType}
          onToggle={onToggle}
        />
      )}
      {settings}
      <section>
        <div className="section-heading">
          <h3>탐지 항목</h3>
          {editing ? (
            <button className="button small" onClick={onAdd}>
              + 박스 추가
            </button>
          ) : (
            <div className="bulk">
              <button disabled={!rows.length} onClick={() => onAll("on")}>
                모두 가리기
              </button>
              <button disabled={!rows.length} onClick={() => onAll("off")}>
                모두 해제
              </button>
            </div>
          )}
        </div>
        {!rows.length && (
          <p className="empty-copy">
            찾은 민감정보가 없습니다. 놓친 부분은 편집에서 직접 가릴 수
            있습니다.
          </p>
        )}
        {(["secret", "pii", "manual", "aux"] as const).map((group) => {
          const items = rows.filter(
            ([b]) =>
              (b.source === "manual" ? "manual" : typeInfo(b.type).group) ===
              group,
          );
          if (!items.length) return null;
          return (
            <div className={`detection-group ${group}`} key={group}>
              <h4>
                <CategoryIcon group={group} />
                {
                  {
                    secret: "시크릿",
                    pii: "개인정보",
                    manual: "직접 추가",
                    aux: "보조 항목",
                  }[group]
                }{" "}
                <span>{items.length}</span>
              </h4>
              <ul>
                {items.map((span) => {
                  const [b] = span;
                  return (
                    <li
                      key={b.spanId}
                      id={`detection-${b.spanId}`}
                      className={`detection-row ${active?.spanId === b.spanId ? "selected" : ""}`}
                    >
                      <button
                        className="row-select"
                        onClick={() => onSelect(b.id)}
                        aria-pressed={active?.spanId === b.spanId}
                      >
                        <strong>{typeInfo(b.type).label}</strong>
                        <small>
                          {b.confidence !== null
                            ? `${Math.round(b.confidence * 100)}% · ${SOURCE[b.source]}`
                            : `${Math.round(b.box[2])} × ${Math.round(b.box[3])} px`}
                          {span.some(needsReviewBox) && " · 확인 필요"}
                        </small>
                        <small>
                          {span.length > 1 && `${span.length}개 영역 · `}
                          {b.masked ? "가려짐" : "가려지지 않음"}
                        </small>
                      </button>
                      <Switch
                        checked={b.masked}
                        label={`${typeInfo(b.type).label} 가리기`}
                        onChange={() => onToggle(b.id)}
                      />
                    </li>
                  );
                })}
              </ul>
            </div>
          );
        })}
      </section>
      {!editing && (
        <section className="edit-prompt">
          <h3>놓친 부분이 있나요?</h3>
          <p>편집에서 가릴 곳을 드래그하면 박스가 추가됩니다.</p>
          <button className="text-button" onClick={onEdit}>
            편집으로 전환 →
          </button>
        </section>
      )}
    </aside>
  );
}

function BoxEditor({
  active,
  onDelete,
  onType,
  onToggle,
}: {
  active: Box;
  onDelete: (id: string) => void;
  onType: (id: string, type: string) => void;
  onToggle: (id: string) => void;
}) {
  return (
    <section className="selection-editor" aria-label="선택한 박스 편집">
      <div className="section-heading">
        <h3>선택한 박스</h3>
        <button
          className="danger text-button"
          onClick={() => onDelete(active.id)}
        >
          삭제
        </button>
      </div>
      <label className="field">
        종류
        <select
          aria-label="종류"
          value={active.type}
          onChange={(e) => onType(active.id, e.target.value)}
        >
          <option value="manual">직접 추가</option>
          {LABEL_GROUPS.map((g) => (
            <optgroup label={g.label} key={g.label}>
              {g.types.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.label}
                </option>
              ))}
            </optgroup>
          ))}
        </select>
      </label>
      <div className="switch-row">
        <span>이 박스 가리기</span>
        <Switch
          checked={active.masked}
          label="선택한 박스 가리기"
          onChange={() => onToggle(active.id)}
        />
      </div>
      <small>박스를 끌어 옮기고 모서리를 끌어 크기를 조절하세요.</small>
    </section>
  );
}
