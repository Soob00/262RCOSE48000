---
version: alpha
name: PixelClean
description: Korean screenshot redaction workspace, based on the supplied November 2026 screen designs.
colors:
  primary: "#3f5fe8"
  background: "#0b0d12"
  surface: "#12151c"
  text: "#eceff5"
  secret: "#f5a524"
  pii: "#3cc8e0"
typography:
  sans:
    fontFamily: '"IBM Plex Sans KR", "Apple SD Gothic Neo", "Malgun Gothic", system-ui, sans-serif'
  mono:
    fontFamily: '"JetBrains Mono", Consolas, monospace'
rounded:
  sm: "4px"
  md: "8px"
  lg: "12px"
spacing:
  panel: "20px"
  section: "24px"
components:
  button:
    height: "40px"
  switch:
    width: "36px"
    height: "20px"
---

## Overview

PixelClean is a Korean product tool for checking screenshots before sharing. The user supplied `pixelclean-screens.html` and `pixelclean-dev-spec.md` v0.2 on 2026-11-02 as the redesign reference. Preserve the focused paste → inspect → copy workflow, existing detection API, and evaluation labeling tools. No Japan-market scope is inferred.

The signature is a quiet dark image workspace with amber secret regions and cyan personal-information regions. Avoid marketing sections, decorative gradients, security guarantees, and success colors in detection summaries.

## Colors

Runtime ownership: `frontend/src/index.css` is the canonical token source (Model B). Its `:root` and `[data-theme="light"]` tokens implement the supplied specification; this file mirrors the principal accepted values. Controls and panels consume those variables directly. `--accent-500` maps primary actions, `--bg-000` the workspace, `--bg-100` panels, `--ink-100` text, and `--cat-secret` / `--cat-pii` category markers. Category colors do not encode safety.

Export colors in `export.ts` are fixed black, white, and gray, independent of theme. Light theme overrides surfaces, text, and category contrast; it never alters the exported image. Scrollbar roles are global CSS tokens, including hover, active, and forced-color behavior.

## Typography

Use the supplied Korean sans and monospace font stacks with installed-font fallbacks; no external font request is required. Main headline is 28/36, panel title 20/28, body 14/22, and captions at least 12/16. Tiny keycaps and category chips use 11/16. Export labels use a deterministic installed Korean font stack shared by preview and download.

## Layout

56px minimum wrapping header; workspace flex basis 640px and side panel 340px. Idle content max width 680px. Below 1000px, panels flow below the image and tabs move to a separate row. The panel is never sticky or viewport-height locked. Image viewport alone scrolls for zoom, with a floating toolbar.

## Elevation & Depth

Only the image, popover, help, and toast use shadows. Ordinary settings and rows use borders and tonal surfaces. The original image is visible only in editing or during the held before/after action.

## Shapes

4px chips/keycaps, 8px controls and rows, 12px upload and overlay containers; switches are pills. Manual regions have dashed outlines.

## Components

| Capability     | Canonical owner                           | Source of truth                                             | Allowed variants                         | Verification                      |
| -------------- | ----------------------------------------- | ----------------------------------------------------------- | ---------------------------------------- | --------------------------------- |
| Select/Listbox | native select in BoxEditor and LabelPanel | Existing native controls; OS popup geometry accepted        | native                                   | browser keyboard/open-state check |
| Form           | LabelPanel and BoxEditor                  | docs/contracts.md annotation and pixel coordinate contracts | labels, numeric geometry                 | unit/browser checks               |
| Scrollbar      | index.css global baseline                 | runtime theme tokens                                        | standard + WebKit fallback               | browser computed style            |
| Toast          | App notice live region                    | transient non-sensitive feedback                            | save/copy/info                           | browser workflow                  |
| Upload         | App open/run                              | docs/contracts.md; file size/type limits                    | paste/drop/picker                        | frontend/ui_check.py              |
| Mask rendering | export.ts drawMasks                       | supplied spec, sections 8–9                                 | preview/export                           | pixel equality check              |
| Selection      | boxes.ts spanId and ResultPanel           | docs/contracts.md section 2                                 | grouped detection, individual annotation | unit/browser checks               |

`Controls.tsx` owns segmented controls, switches, mask settings, and keyboard help. `BoxEditor` is shared by the desktop nonmodal popover and narrow-screen panel; it does not trap focus. The discard dialog uses native `showModal()` for focus trapping, Escape, background isolation, and return focus. Reversible box edits use 50-step undo, not confirmations. Busy/error states block exporting until detection succeeds. Requests are abortable and stale responses are ignored.

Native selects are deliberate: platform popup styling is acceptable for taxonomy and annotation fields. Korean labels and accessible names apply throughout. Input/IME contexts retain their own keyboard behavior.

## Do's and Don'ts

- Do draw preview and PNG masks with the same function, with 3 image-pixel padding.
- Do keep image data and annotation history in memory, storing only display/detection preferences.
- Do preserve auxiliary `hash_or_id` / `placeholder` defaults from the existing API contract. Other detection candidates start masked, except explicitly deselected target categories.
- Do state that detection can miss information and offer manual correction.
- Don't fabricate preview strings, detailed reasons, or same-value identifiers: the current API supplies none. Same-value bulk selection awaits a real API field; span grouping already works.
- Don't advertise the 2-second target as a measured guarantee.
- Don't send screenshots to third-party services or add external fonts solely for this redesign.
