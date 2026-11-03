import type { KeyboardEvent } from "react";
import { MASK_COLORS } from "./export.ts";

export function Switch({
  checked,
  label,
  onChange,
}: {
  checked: boolean;
  label: string;
  onChange: () => void;
}) {
  return (
    <button
      type="button"
      className="switch"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      onClick={onChange}
    >
      <span />
    </button>
  );
}

export function Segmented({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: string;
  options: { value: string; label: string }[];
  onChange: (value: string) => void;
}) {
  function arrows(e: KeyboardEvent<HTMLDivElement>) {
    if (!["ArrowLeft", "ArrowRight"].includes(e.key)) return;
    e.preventDefault();
    const index =
      (options.findIndex((o) => o.value === value) +
        (e.key === "ArrowRight" ? 1 : -1) +
        options.length) %
      options.length;
    onChange(options[index].value);
    e.currentTarget.querySelectorAll("button")[index]?.focus();
  }
  return (
    <div
      className="segments"
      role="group"
      aria-label={label}
      onKeyDown={arrows}
    >
      {options.map((o) => (
        <button
          key={o.value}
          aria-pressed={value === o.value}
          onClick={() => onChange(o.value)}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function MaskSettings({
  color,
  labels,
  onColor,
  onLabels,
}: {
  color: string;
  labels: boolean;
  onColor: (value: string) => void;
  onLabels: () => void;
}) {
  return (
    <section className="settings-section">
      <h3>가림 방식</h3>
      <Segmented
        label="가림 방식"
        value={color}
        options={MASK_COLORS}
        onChange={onColor}
      />
      <div className="switch-row">
        <span>가린 자리에 종류 표시</span>
        <Switch
          checked={labels}
          label="가린 자리에 종류 표시"
          onChange={onLabels}
        />
      </div>
    </section>
  );
}

export const TARGETS = [
  {
    label: "API 키·토큰",
    types: ["api_key", "token", "private_key"],
    group: "secret",
  },
  { label: "비밀번호", types: ["password"], group: "secret" },
  { label: "접속 문자열", types: ["connection_string"], group: "secret" },
  { label: "이메일", types: ["email"], group: "pii" },
  { label: "전화번호", types: ["phone"], group: "pii" },
];

export function KeysHelp() {
  return (
    <details
      className="help"
      onPointerEnter={(e) => { if (e.pointerType === 'mouse') e.currentTarget.open = true; }}
      onPointerLeave={(e) => { if (e.pointerType === 'mouse') e.currentTarget.open = false; }}
      onFocus={(e) => { e.currentTarget.open = true; }}
      onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) e.currentTarget.open = false; }}
    >
      <summary aria-label="단축키 보기">?</summary>
      <div>
        <strong>단축키</strong>
        {[
          ["붙여넣기", "Ctrl/⌘ V"],
          ["결과 복사", "Ctrl/⌘ C"],
          ["미리보기 / 편집", "E"],
          ["원본 보기 (누르는 동안)", "B"],
          ["확대 / 축소 / 맞춤", "+ / − / 0"],
          ["선택 항목 가림", "Space"],
          ["박스 삭제", "Delete"],
          ["이동 / 10px 이동", "방향키 / Shift"],
          ["실행 취소 / 다시 실행", "Ctrl/⌘ Z / Shift Z"],
          ["선택 해제", "Esc"],
        ].map(([label, key]) => (
          <p key={label}>
            <span>{label}</span>
            <kbd>{key}</kbd>
          </p>
        ))}
      </div>
    </details>
  );
}
