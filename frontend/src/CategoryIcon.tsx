import type { Group } from "./taxonomy.ts";

const shapes = {
  secret: <><circle cx="8" cy="8" r="5" /><path d="m12 12 9 9m-6-6 3-3m0 6 3-3" /></>,
  pii: <><circle cx="12" cy="7" r="4" /><path d="M4 21v-2a8 8 0 0 1 16 0v2" /></>,
  aux: <path d="M12 4v16M4 12h16" />,
  manual: <circle cx="12" cy="12" r="5" fill="currentColor" />,
};

export function CategoryIcon({ group, color }: { group: Group; color?: string }) {
  return (
    <svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24"
      fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      style={{ flexShrink: 0, color: color ?? `var(--cat-${group === "aux" ? "manual" : group})` }}>
      {shapes[group]}
    </svg>
  );
}
