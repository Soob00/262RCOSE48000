import { type ReactNode, useEffect, useState } from "react";
import type { LatencyMs } from "./api.ts";
import { type Box, byPosition } from "./boxes.ts";
import { LABEL_GROUPS, typeInfo } from "./taxonomy.ts";
import { CategoryIcon } from "./CategoryIcon.tsx";

const SOURCE_LABEL = {
  rule: "규칙",
  model: "모델",
  both: "규칙+모델",
  manual: "수동",
};
const TARGET_MS = 2000; // KPI: E2E 2초 이내
const ms = (v: number) =>
  v >= 1000 ? `${(v / 1000).toFixed(2)}초` : `${Math.round(v)}ms`;

interface Props {
  boxes: Box[];
  selected: string | null;
  picked: string[]; // 라벨링 모드에서 Ctrl·Shift+클릭으로 함께 고른 줄
  loading: boolean;
  labeling: boolean;
  latency: (LatencyMs & { roundtrip: number }) | null;
  panel: ReactNode; // 라벨링 모드의 화면 정보·내보내기
  onSelect: (id: string, multi: boolean) => void;
  onToggle: (id: string) => void;
  onDelete: (id: string) => void;
  onSetAll: (to: "on" | "off" | "default") => void;
  onType: (id: string, type: string) => void;
  onText: (id: string, text: string) => void;
}

// 가려질 글자 자체는 보여 주지 않는다 — 타입·신뢰도·출처만. 라벨링 모드에서만 주석자가 직접 적은 가짜 값을 보여 준다
export default function BoxList(props: Props) {
  const [showValues, setShowValues] = useState(false);
  const { boxes, selected, picked, loading, labeling, latency, panel } = props;
  const regions = new Map<string, number>();
  for (const b of boxes) regions.set(b.spanId, (regions.get(b.spanId) ?? 0) + 1);
  const rows = [...boxes].sort(byPosition);

  // 화면에서 박스를 고르면 목록이 그 줄로 스크롤된다
  useEffect(() => {
    if (selected)
      document
        .getElementById(`row-${selected}`)
        ?.scrollIntoView({ block: "nearest" });
  }, [selected]);

  return (
    <aside className={`list${labeling ? " labeling" : ""}`}>
      <div className="list-head">
        <div className="list-title">
          <h2>박스 {boxes.length}개</h2>
          {!labeling && (
            <span>가림 {boxes.filter((b) => b.masked).length}개</span>
          )}
        </div>
        {latency && (
          <p
            className={`latency${latency.roundtrip > TARGET_MS ? " slow" : ""}`}
            title="왕복: 요청을 보내고 결과를 받기까지(업로드 포함). 서버: 백엔드가 잰 OCR + 탐지. 목표는 2초 이내"
          >
            왕복 {ms(latency.roundtrip)}
            {latency.roundtrip > TARGET_MS && " (2초 초과)"} · 서버{" "}
            {ms(latency.total)} (OCR {ms(latency.ocr)} + 탐지{" "}
            {ms(latency.detect)})
          </p>
        )}
        {labeling ? (
          <>
            {panel}
            <button
              className="button small"
              aria-pressed={showValues}
              onClick={() => setShowValues((v) => !v)}
            >
              {showValues ? "입력한 라벨 값 숨기기" : "입력한 라벨 값 보기"}
            </button>
          </>
        ) : (
          <div className="segmented" role="group" aria-label="한꺼번에 바꾸기">
            <button
              className="button"
              disabled={!boxes.length}
              onClick={() => props.onSetAll("on")}
            >
              전부 가리기
            </button>
            <button
              className="button"
              disabled={!boxes.length}
              onClick={() => props.onSetAll("off")}
            >
              전부 해제
            </button>
            <button
              className="button"
              disabled={!boxes.length}
              onClick={() => props.onSetAll("default")}
            >
              기본값으로
            </button>
          </div>
        )}
      </div>
      {rows.length === 0 ? (
        <p className="empty">
          {loading
            ? "탐지 중…"
            : "표시할 박스가 없습니다. 이미지의 빈 영역을 드래그해 직접 추가할 수 있습니다."}
        </p>
      ) : (
        <ul>
          {rows.map((b) => {
            const info = typeInfo(b.type);
            const n = regions.get(b.spanId) ?? 1;
            const cls = [
              !labeling && !b.masked && "off",
              b.id === selected && "selected",
              picked.includes(b.id) && "picked",
            ];
            return (
              <li
                key={b.id}
                id={`row-${b.id}`}
                className={cls.filter(Boolean).join(" ")}
              >
                <button
                  className="button small"
                  aria-label={`${info.label} 박스 선택`}
                  aria-pressed={b.id === selected}
                  onClick={(e) =>
                    props.onSelect(b.id, e.ctrlKey || e.metaKey || e.shiftKey)
                  }
                >
                  선택
                </button>
                {!labeling && (
                  <input
                    type="checkbox"
                    checked={b.masked}
                    onChange={() => props.onToggle(b.id)}
                    aria-label="내보낼 때 가리기"
                  />
                )}
                <CategoryIcon group={info.group} color={info.color} />
                {labeling ? (
                  <select
                    className={`type-select${b.type === "manual" ? " missing" : ""}`}
                    value={b.type}
                    onChange={(e) => props.onType(b.id, e.target.value)}
                    aria-label="타입"
                  >
                    {b.type === "manual" && (
                      <option value="manual" disabled>
                        타입 선택
                      </option>
                    )}
                    {LABEL_GROUPS.map((g) => (
                      <optgroup key={g.label} label={g.label}>
                        {g.types.map((t) => (
                          <option key={t.id} value={t.id}>
                            {t.label}
                          </option>
                        ))}
                      </optgroup>
                    ))}
                  </select>
                ) : (
                  <span className="type" title={b.type}>
                    {info.label}
                  </span>
                )}
                {b.confidence !== null && (
                  <span className="conf">
                    {Math.round(b.confidence * 100)}%
                  </span>
                )}
                <span
                  className={`badge${b.source === "manual" ? " manual" : ""}`}
                >
                  {SOURCE_LABEL[b.source]}
                </span>
                {b.reason === "needs_review" && (
                  <span className="badge" title="판별기는 예시값으로 봤지만 비밀번호 자리라 가렸습니다">
                    확인 필요
                  </span>
                )}
                {n > 1 && <span className="badge">{n}개 영역</span>}
                <button
                  className="icon-button remove"
                  aria-label="삭제"
                  onClick={(e) => {
                    e.stopPropagation();
                    props.onDelete(b.id);
                  }}
                >
                  ×
                </button>
                {labeling && (
                  <input
                    className={`label-text${!b.text.trim() && info.group !== "aux" ? " missing" : ""}`}
                    type={showValues ? "text" : "password"}
                    value={b.text}
                    placeholder="화면에 보이는 값 그대로"
                    spellCheck={false}
                    autoComplete="off"
                    aria-label="값"
                    onChange={(e) => props.onText(b.id, e.target.value)}
                  />
                )}
              </li>
            );
          })}
        </ul>
      )}
      <footer className="keys">
        <p>
          {labeling ? "클릭 선택 · Ctrl·Shift+클릭 여러 줄" : "클릭 켜고 끄기"}{" "}
          · 빈 곳 드래그 추가 · 박스 드래그 이동 · 모서리 크기
        </p>
        <dl>
          {!labeling && (
            <div>
              <dt>
                <kbd>Space</kbd>
              </dt>
              <dd>켜고 끄기</dd>
            </div>
          )}
          <div>
            <dt>
              <kbd>Delete</kbd>
            </dt>
            <dd>삭제</dd>
          </div>
          <div>
            <dt>
              <kbd>Esc</kbd>
            </dt>
            <dd>선택 해제</dd>
          </div>
          <div>
            <dt>
              <kbd>←↑↓→</kbd>
            </dt>
            <dd>
              이동 · <kbd>Shift</kbd> 10px
            </dd>
          </div>
        </dl>
      </footer>
    </aside>
  );
}
