"""Sample → 화면 종류별 HTML. 민감 세그먼트는 <span class="pc">로 감싸 렌더 후 정답 픽셀 박스를 얻는다."""
from __future__ import annotations

import html
import random

from pixelclean.data.synth.templates import Sample

MONO = ("Consolas", "Cascadia Mono", "Courier New", "D2Coding", "Lucida Console")
SANS = ("Malgun Gothic", "Segoe UI", "Arial", "Gulim", "Dotum")

THEMES = {
    "terminal": [("#0c0c0c", "#cccccc"), ("#1e1e2e", "#cdd6f4"), ("#300a24", "#eeeeec"), ("#ffffff", "#1f2328")],
    "ide": [("#1e1e1e", "#d4d4d4"), ("#282c34", "#abb2bf"), ("#ffffff", "#24292e"), ("#fdf6e3", "#586e75")],
    "browser": [("#ffffff", "#222222"), ("#f6f8fa", "#1f2328"), ("#18191c", "#e6e6e6")],
    "chat": [("#b2c7d9", "#111111"), ("#ffffff", "#191919"), ("#1b1b1f", "#ececec")],
}

BASE_CSS = """
* { box-sizing: border-box; } body { margin: 0; padding: %(pad)dpx; background: %(bg)s; color: %(fg)s;
  font-family: %(font)s; font-size: %(size)dpx; line-height: %(lh).2f; }
.ln { white-space: pre-wrap; word-break: break-all; min-height: 1em; }
.browser .ln { padding: 6px 0; border-bottom: 1px solid rgba(128,128,128,.25); }
.browser .ln:first-child { font-size: 1.4em; font-weight: 700; border: 0; }
.chat .ln { display: table; margin: 6px 0; padding: 8px 12px; border-radius: 14px; max-width: 80%%;
  background: rgba(255,255,255,.55); }
.chat .ln.me { margin-left: auto; background: #fee500; color: #111; }
.ide { counter-reset: n; } .ide .ln::before { counter-increment: n; content: counter(n); display: inline-block;
  width: 3em; opacity: .45; }
"""


def to_html(sample: Sample, r: random.Random) -> tuple[str, dict]:
    bg, fg = r.choice(THEMES[sample.kind])
    mono = sample.kind in ("terminal", "ide")
    meta = {"kind": sample.kind, "bg": bg, "font_size": r.choice((12, 13, 14, 15, 16, 18, 20)),
            "font": r.choice(MONO if mono else SANS), "dpr": r.choice((1, 1, 1.25, 1.5, 2)),
            "width": r.choice((720, 960, 1280, 1440))}
    css = BASE_CSS % {"pad": r.choice((12, 20, 32)), "bg": bg, "fg": fg, "size": meta["font_size"],
                      "font": f"'{meta['font']}', {'monospace' if mono else 'sans-serif'}",
                      "lh": r.choice((1.3, 1.5, 1.7))}
    rows, k = [], 0
    for line in sample.lines:
        cells = []
        for text, typ in line:
            esc = html.escape(text)
            if typ:
                cells.append(f'<span class="pc" data-type="{typ}" data-id="{k}">{esc}</span>')
                k += 1
            else:
                cells.append(esc)
        me = " me" if sample.kind == "chat" and r.random() < 0.4 else ""
        rows.append(f'<div class="ln{me}">{"".join(cells)}</div>')
    doc = (f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><style>{css}</style></head>'
           f'<body class="{sample.kind}">{"".join(rows)}</body></html>')
    return doc, meta
