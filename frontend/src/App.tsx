import { useEffect, useRef, useState } from "react";
import { buildAnnotation, problems } from "./annotation.ts";
import type { ServerMeta, Preset } from "./api.ts";
import {
  editBoxes,
  markSaved,
  newPhoto,
  saveLabel,
  undoEdit,
  validateFiles,
  type Photo,
} from "./photos.ts";
import { usePhotos } from "./usePhotos.ts";
import { renderArchive } from "./archive.ts";
import { nextZoom, zoomLabel } from "./zoom.ts";
import PhotoBar from "./PhotoBar.tsx";
import BoxList from "./BoxList.tsx";
import {
  type Box,
  linkSpans,
  manualBox,
  moveBy,
  type Rect,
  setAll,
  toggleSpan,
  unlinkBox,
} from "./boxes.ts";
import { download, MASK_COLORS, renderMasked } from "./export.ts";
import LabelPanel from "./LabelPanel.tsx";
import Viewer from "./Viewer.tsx";
import { KeysHelp, MaskSettings, Segmented, TARGETS } from "./Controls.tsx";
import ResultPanel from "./ResultPanel.tsx";
import { CategoryIcon } from "./CategoryIcon.tsx";

function stored(key: string, fallback: string) {
  try {
    return localStorage.getItem(key) ?? fallback;
  } catch {
    return fallback;
  }
}
const ARROWS: Record<string, [number, number]> = {
  ArrowLeft: [-1, 0],
  ArrowRight: [1, 0],
  ArrowUp: [0, -1],
  ArrowDown: [0, 1],
};
export default function App({
  config,
  offline,
  blind,
}: {
  config: ServerMeta;
  offline: boolean;
  blind: boolean;
}) {
  const [activeId, setActiveId] = useState<number | null>(null);
  const nextId = useRef(1);
  const annotator = useRef("");
  const [selected, setSelected] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [defaultColor, setColor] = useState(() => {
    const v = stored("pixelclean.color", "#000000");
    return MASK_COLORS.some((c) => c.value === v) ? v : "#000000";
  });
  const [preset, setPreset] = useState<Preset>(() => {
    const v = stored("pixelclean.preset", config.default_preset);
    return config.presets.find((p) => p === v) ?? config.default_preset;
  });
  const [notice, setNotice] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false); // 파일을 창 위로 끌고 오는 중
  // 라벨링 모드(평가셋 정답 만들기): 박스마다 타입·값을 적고 화면 정보를 붙여 JSON으로 내보낸다
  const [labeling, setLabeling] = useState(blind);
  const [picked, setPicked] = useState<string[]>([]);
  const fileInput = useRef<HTMLInputElement>(null);
  const nextManual = useRef(0);
  const nextSpan = useRef(0);
  const [view, setView] = useState<"preview" | "edit">("preview");
  useEffect(() => {
    const sync = () => setView(location.hash === "#edit" ? "edit" : "preview");
    window.addEventListener("hashchange", sync);
    return () => window.removeEventListener("hashchange", sync);
  }, []);
  const [defaultLabels, setLabels] = useState(
    () => stored("pixelclean.labels", "true") === "true",
  );
  const [theme, setTheme] = useState(() =>
    stored("pixelclean.theme", "dark") === "light" ? "light" : "dark",
  );
  const [excluded, setExcluded] = useState<string[]>(() => {
    try {
      const v: unknown = JSON.parse(stored("pixelclean.excluded", "[]"));
      return Array.isArray(v)
        ? v.filter((x): x is string => typeof x === "string")
        : [];
    } catch {
      return [];
    }
  });
  const [original, setOriginal] = useState(false);
  const [fitScale, setFitScale] = useState<number | null>(null);
  const [zoom, setZoom] = useState<number | null>(null);
  const scale = zoom ?? fitScale;
  const [elapsed, setElapsed] = useState(0);
  const [exporting, setExporting] = useState(false);
  const [zipProgress, setZipProgress] = useState<number | null>(null);
  const { photos, setPhotos, updatePhoto } = usePhotos(
    config.limits.max_pixels,
    preset,
    excluded,
    blind,
  );
  const image = photos.find((p) => p.id === activeId);
  const saved = image && saveLabel(image);
  const size = image?.size ?? null;
  const boxes = image?.boxes ?? [];
  const ready = image?.status === "ready";
  const waiting = image?.status === "waiting";
  const loading = waiting || image?.status === "scanning";
  const color = image?.color ?? defaultColor;
  const labels = image?.labels ?? defaultLabels;
  const targets = TARGETS.filter((t) =>
    t.types.some((type) => config.types.includes(type)),
  );
  const hasPii = targets.some((t) => t.group === "pii");
  const gestureActive = useRef(false);
  const gestureRecorded = useRef(false);
  const discardDialog = useRef<HTMLDialogElement>(null);
  const [closingId, setClosingId] = useState<number | null>(null);
  const closingPhoto = photos.find((p) => p.id === closingId);
  const toastTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => {
    try {
      localStorage.setItem("pixelclean.color", defaultColor);
      localStorage.setItem("pixelclean.labels", String(defaultLabels));
      localStorage.setItem("pixelclean.preset", preset);
      localStorage.setItem("pixelclean.theme", theme);
      localStorage.setItem("pixelclean.excluded", JSON.stringify(excluded));
    } catch {
      /* Private browsing may disable settings storage. */
    }
    document.documentElement.dataset.theme = theme;
  }, [defaultColor, defaultLabels, preset, theme, excluded]);
  useEffect(() => {
    if (!loading) return;
    setElapsed(0);
    const timer = setInterval(() => setElapsed((v) => v + 1), 1000);
    return () => clearInterval(timer);
  }, [loading, waiting, activeId]);
  useEffect(
    () => () => {
      if (toastTimer.current) clearTimeout(toastTimer.current);
    },
    [],
  );
  function switchPhoto(id: number | null) {
    if (activeId === id) return;
    setActiveId(id);
    setOriginal(false);
    setSelected(null);
    setPicked([]);
    setZoom(null);
    setFitScale(null);
    setError(null);
    setNotice(null);
    gestureActive.current = false;
  }

  function requestClose(id: number | null = null) {
    setClosingId(id);
    discardDialog.current?.showModal();
  }

  function closePhotos() {
    discardDialog.current?.close();
    if (closingPhoto && photos.length > 1) {
      if (closingPhoto === image) {
        const index = photos.indexOf(closingPhoto);
        switchPhoto((photos[index + 1] ?? photos[index - 1]).id);
      }
      setPhotos((list) => list.filter((p) => p.id !== closingPhoto.id));
    } else {
      setPhotos([]);
      switchPhoto(null);
      setView("preview");
      setLabeling(blind);
    }
  }

  function changePhoto(update: (p: Photo) => Photo) {
    if (image) updatePhoto(image.id, update);
  }

  function retry() {
    setError(null);
    changePhoto((p) => ({ ...p, status: "waiting", error: null }));
  }

  function fail(message: string) {
    changePhoto((p) => ({
      ...p,
      status: "failed",
      error: message,
      size: null,
    }));
  }

  function undo(redo = false) {
    changePhoto((p) => undoEdit(p, redo, labeling));
  }
  function changeZoom(direction: 1 | -1) {
    if (!ready || fitScale === null) return;
    setZoom((prev) => {
      const current = prev ?? fitScale;
      const next = nextZoom(current, direction);
      return next === current ? prev : next;
    });
  }

  function openFiles(files: FileList) {
    if (discardDialog.current?.open || zipProgress !== null) return;
    const { valid, warning } = validateFiles(Array.from(files), config);
    if (valid.length) {
      const batch = valid.map((file) =>
        newPhoto(
          nextId.current++,
          file,
          annotator.current,
          defaultColor,
          defaultLabels,
        ),
      );
      setPhotos((list) => [...list, ...batch]);
      switchPhoto(batch[0].id);
      setView("preview");
    }
    setError(warning);
  }

  // 붙여넣기(Ctrl+V)와 드래그 앤 드롭은 화면 어디서나 받는다
  useEffect(() => {
    const onPaste = (e: ClipboardEvent) => {
      if ((e.target as HTMLElement).matches?.("input, textarea")) return; // 라벨 값 입력칸에 붙여넣는 중
      const files = e.clipboardData?.files;
      if (files?.length) {
        e.preventDefault();
        openFiles(files);
      } else {
        setNotice(
          "클립보드에 이미지가 없습니다. 스크린샷을 찍은 뒤 다시 붙여넣어 주세요.",
        );
        if (toastTimer.current) clearTimeout(toastTimer.current);
        toastTimer.current = setTimeout(() => setNotice(null), 3000);
      }
    };
    const onDragOver = (e: DragEvent) => {
      e.preventDefault();
      if (zipProgress === null && e.dataTransfer?.types.includes("Files"))
        setDragging(true);
    };
    const onDragLeave = (e: DragEvent) => {
      if (!e.relatedTarget) setDragging(false); // 창 밖으로 나갔을 때만 (안쪽 요소 사이 이동은 무시)
    };
    const onDrop = (e: DragEvent) => {
      e.preventDefault();
      setDragging(false);
      const files = e.dataTransfer?.files;
      if (files?.length) openFiles(files);
    };
    window.addEventListener("paste", onPaste);
    window.addEventListener("dragover", onDragOver);
    window.addEventListener("dragleave", onDragLeave);
    window.addEventListener("drop", onDrop);
    return () => {
      window.removeEventListener("paste", onPaste);
      window.removeEventListener("dragover", onDragOver);
      window.removeEventListener("dragleave", onDragLeave);
      window.removeEventListener("drop", onDrop);
    };
  });

  // 다른 사진으로 이동해도 내보내지 않은 라벨은 메모리에 남는다.
  const unsaved = photos.some((p) => p.labelsDirty);
  useEffect(() => {
    if (!unsaved) return;
    const onBeforeUnload = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, [unsaved]);

  const edit = (fn: (bs: Box[]) => Box[]) => {
    const record = !gestureActive.current || !gestureRecorded.current;
    gestureRecorded.current = true;
    changePhoto((p) => editBoxes(p, fn, record, labeling));
  };
  const select = (id: string | null) => {
    setPicked([]);
    setSelected(id);
  };
  const toggle = (id: string) => edit((bs) => toggleSpan(bs, id));
  const remove = (id: string) => {
    edit((bs) =>
      bs.filter((b) =>
        labeling
          ? b.id !== id
          : b.spanId !== bs.find((x) => x.id === id)?.spanId,
      ),
    );
    setPicked((p) => p.filter((x) => x !== id));
    if (selected === id) setSelected(null);
  };
  // 내보내기: 켜진 박스만 단색으로 칠한 새 PNG. 탐지 중에는 막는다 — 박스가 오기 전에 저장하면 그대로 새어 나간다
  const masked = boxes.filter((b) => b.masked).length;
  const canExport = ready && size !== null && !exporting;
  const canArchive =
    !blind &&
    photos.length > 1 &&
    !exporting &&
    photos.every((p) => p.status === "ready" && p.size !== null);
  const notify = (message: string) => {
    setNotice(message);
    if (toastTimer.current) clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(() => setNotice(null), 3000);
  };
  const done = (what: string) => {
    const which =
      photos.length > 1 && image
        ? `${photos.indexOf(image) + 1}번 사진 · `
        : "";
    notify(`${which}${what} (박스 ${masked}개 가림)`);
  };
  async function saveAll() {
    if (!canArchive) return;
    setExporting(true);
    setZipProgress(0);
    setError(null);
    try {
      const zip = await renderArchive(photos, setZipProgress);
      download(
        zip,
        `pixelclean-${new Date().toISOString().replace(/[:.]/g, "-")}.zip`,
      );
      setPhotos((list) => markSaved(list, photos));
      notify(`사진 ${photos.length}장을 ZIP으로 저장했습니다`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setExporting(false);
      setZipProgress(null);
    }
  }
  async function save() {
    if (!image || !canExport) return;
    setExporting(true);
    setError(null);
    try {
      download(
        await renderMasked(image.file, boxes, color, labels),
        `pixelclean-${new Date().toISOString().replace(/[:.]/g, "-")}.png`,
      );
      setPhotos((list) => markSaved(list, [image]));
      done("PNG로 저장했습니다");
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setExporting(false);
    }
  }
  async function copy() {
    if (!image || !canExport) return;
    setExporting(true);
    try {
      // Blob 대신 Promise를 넘겨야 Safari에서도 클릭 직후(사용자 동작)로 인정된다
      await navigator.clipboard.write([
        new ClipboardItem({
          "image/png": renderMasked(image.file, boxes, color, labels),
        }),
      ]);
      done("클립보드에 복사했습니다");
    } catch (e) {
      setError(
        `클립보드 복사를 사용할 수 없습니다. PNG 저장을 이용해 주세요. ${e instanceof Error ? e.message : ""}`,
      );
    } finally {
      setExporting(false);
    }
  }

  const update = (id: string, patch: Partial<Box>) =>
    edit((bs) => bs.map((b) => (b.id === id ? { ...b, ...patch } : b)));
  const reshape = (id: string, box: Rect) => {
    if (!size || box.some((v) => !Number.isFinite(v))) return;
    const w = Math.max(1, Math.min(size[0], box[2])),
      h = Math.max(1, Math.min(size[1], box[3]));
    update(id, { box: moveBy([box[0], box[1], w, h], 0, 0, size) });
  };
  const add = (box: Rect) => {
    const id = `m${nextManual.current++}`;
    edit((bs) => [...bs, manualBox(id, box)]);
    select(id);
  };

  // 목록 줄 클릭: 라벨링 모드에서 Ctrl·Shift+클릭이면 여러 줄을 고른다(같은 스팬으로 묶기용)
  function pick(id: string, multi: boolean) {
    if (!labeling || !multi) return select(id);
    setPicked((p) => {
      const base = p.length ? p : selected ? [selected] : [];
      return base.includes(id) ? base.filter((x) => x !== id) : [...base, id];
    });
    setSelected(id);
  }
  const link = () => {
    edit((bs) => linkSpans(bs, picked));
    setPicked([]);
  };
  const selectedBox = boxes.find((b) => b.id === selected);
  const canUnlink =
    !!selectedBox &&
    boxes.some(
      (b) => b.id !== selectedBox.id && b.spanId === selectedBox.spanId,
    );
  const unlink = () => {
    if (selectedBox)
      edit((bs) => unlinkBox(bs, selectedBox.id, `x${nextSpan.current++}`));
  };

  function exportLabels() {
    if (!image || !size || !ready) return;
    const { meta } = image;
    const missing = problems(boxes, meta);
    if (missing.length)
      return setError(`라벨을 내보내려면 채워 주세요: ${missing.join(" · ")}`);
    setError(null);
    const json =
      JSON.stringify(buildAnnotation(boxes, meta, size), null, 2) + "\n";
    download(
      new Blob([json], { type: "application/json" }),
      `${meta.file.trim().replace(/\.[^.]+$/, "")}.json`,
    );
    changePhoto((p) => ({ ...p, labelsDirty: false }));
    setNotice(`라벨 JSON을 저장했습니다 (박스 ${boxes.length}개)`);
    if (toastTimer.current) clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(() => setNotice(null), 3000);
  }

  // 키보드: Delete 삭제, Esc 선택 해제, 방향키 1px 이동(Shift 10px), Space 켜고 끄기
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (
        e.defaultPrevented ||
        e.isComposing ||
        discardDialog.current?.open ||
        t.closest("input, textarea, select, [contenteditable]")
      )
        return; // 글자 입력 중
      if (e.key === "Escape") {
        select(null);
        setOriginal(false);
        document
          .querySelectorAll("details.help[open]")
          .forEach((d) => d.removeAttribute("open"));
        return;
      }
      if (!ready) return;
      if (
        (e.ctrlKey || e.metaKey) &&
        e.key.toLowerCase() === "c" &&
        !window.getSelection()?.toString()
      ) {
        e.preventDefault();
        void copy();
        return;
      }
      if (
        (e.ctrlKey || e.metaKey) &&
        e.key.toLowerCase() === "z" &&
        view === "edit"
      ) {
        e.preventDefault();
        undo(e.shiftKey);
        return;
      }
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key.toLowerCase() === "b") {
        e.preventDefault();
        setOriginal(true);
        return;
      }
      if (e.key.toLowerCase() === "e" && !e.repeat) {
        setView((v) => (v === "edit" ? "preview" : "edit"));
        return;
      }
      if (e.key === "+" || e.key === "=") {
        e.preventDefault();
        changeZoom(1);
        return;
      }
      if (e.key === "-") {
        e.preventDefault();
        changeZoom(-1);
        return;
      }
      if (e.key === "0") {
        setZoom(null);
        return;
      }
      if (view !== "edit" && !labeling) return;
      const box = boxes.find((b) => b.id === selected);
      if (!box) return;
      if (e.key === "Delete" || e.key === "Backspace") {
        remove(box.id);
      } else if (e.key === " " && !labeling) {
        if (t.matches("button, input")) return; // 포커스된 버튼·체크박스는 브라우저가 Space로 누른다
        toggle(box.id);
      } else if (e.key in ARROWS && size) {
        const [dx, dy] = ARROWS[e.key].map((v) => (e.shiftKey ? v * 10 : v));
        reshape(box.id, moveBy(box.box, dx, dy, size));
      } else {
        return;
      }
      e.preventDefault(); // Space·방향키로 화면이 스크롤되지 않게
    };
    window.addEventListener("keydown", onKeyDown);
    const release = (e: KeyboardEvent) => {
      if (e.key.toLowerCase() === "b") setOriginal(false);
    };
    const blur = () => setOriginal(false);
    window.addEventListener("keyup", release);
    window.addEventListener("blur", blur);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("keyup", release);
      window.removeEventListener("blur", blur);
    };
  });

  const maskSettings = (
    <MaskSettings
      color={color}
      labels={labels}
      onColor={(value) => {
        setColor(value);
        changePhoto((p) => ({ ...p, color: value }));
      }}
      onLabels={() => {
        setLabels(!labels);
        changePhoto((p) => ({ ...p, labels: !labels }));
      }}
    />
  );
  const editing = view === "edit" || labeling;
  return (
    <div className="app">
      <header className="bar">
        <div className="brand">
          <Logo />
          <h1>픽셀클린</h1>
        </div>
        {image && (
          <div className="file-info">
            <span>{image.file.name}</span>
            <small>
              {size
                ? `${size[0]} × ${size[1]}`
                : loading
                  ? "검사 중"
                  : "검사 실패"}
              {saved && ` · ${saved}`}
            </small>
          </div>
        )}
        {image && photos.length === 1 && (
          <button
            className="button small"
            onClick={() => fileInput.current?.click()}
          >
            + 사진 추가
          </button>
        )}
        {image && (
          <nav className="view-tabs" aria-label="보기 모드">
            {(["preview", "edit"] as const).map((v) => (
              <a
                key={v}
                href={`#${v}`}
                aria-current={view === v ? "page" : undefined}
                onClick={() => {
                  setView(v);
                  setLabeling(false);
                }}
              >
                {v === "preview" ? "미리보기" : "편집"}
              </a>
            ))}
          </nav>
        )}
        <div className="header-actions">
          {image && (
            <>
              <button
                className="button ghost"
                disabled={exporting}
                onClick={() => requestClose()}
              >
                {photos.length > 1 ? "전체 닫기" : "새 이미지"}
              </button>
              <button className="button" disabled={!canExport} onClick={save}>
                PNG 저장
              </button>
              <button
                className="button primary"
                disabled={!canExport}
                onClick={copy}
              >
                클립보드 복사
              </button>
            </>
          )}
          <button
            className="icon-button"
            aria-label={theme === "dark" ? "라이트 테마" : "다크 테마"}
            title="테마 변경"
            onClick={() => setTheme((v) => (v === "dark" ? "light" : "dark"))}
          >
            {theme === "dark" ? "☼" : "☾"}
          </button>
        </div>
      </header>
      <input
        ref={fileInput}
        type="file"
        accept={config.formats.join(",")}
        multiple
        hidden
        onChange={(e) => {
          if (e.target.files?.length) openFiles(e.target.files);
          e.target.value = "";
        }}
      />
      {notice && (
        <div className="toast" role="status">
          {notice}
        </div>
      )}
      {image && photos.length > 1 && (
        <PhotoBar
          photos={photos}
          active={image}
          onSelect={switchPhoto}
          onAdd={() => fileInput.current?.click()}
          onRemove={requestClose}
          exporting={exporting}
          zipProgress={zipProgress}
          canArchive={canArchive}
          onArchive={blind ? undefined : saveAll}
        />
      )}
      {error && (
        <div className="error" role="alert">
          <span>{error}</span>
          <button
            className="icon-button"
            aria-label="오류 닫기"
            onClick={() => setError(null)}
          >
            ×
          </button>
        </div>
      )}
      {image?.error && (
        <div className="error" role="alert">
          <span>{image.error}</span>
          <button className="button" onClick={retry}>
            다시 시도
          </button>
        </div>
      )}
      <div className="workspace">
        {image ? (
          <main className="canvas-area">
            {loading || (ready && editing && !original) ? (
              <div className="canvas-hint">
                {loading
                  ? waiting
                    ? "앞 사진의 검사가 끝나면 시작합니다."
                    : elapsed >= 5
                      ? "평소보다 오래 걸리고 있습니다."
                      : elapsed >= 2
                        ? "조금만 더 기다려 주세요"
                        : "민감정보를 검사하고 있습니다…"
                  : "빈 곳을 드래그해 박스를 추가하고 모서리를 끌어 크기를 조절하세요."}
                {loading && (
                  <button
                    className="text-button"
                    onClick={() =>
                      fail("검사를 취소했습니다. 다시 시도할 수 있습니다.")
                    }
                  >
                    취소
                  </button>
                )}
              </div>
            ) : (
              ready && (
                <ViewNotice
                  key={`${image.id}-${original}`}
                  original={original}
                />
              )
            )}
            <Viewer
              onFitScale={setFitScale}
              key={image.id}
              file={image.file}
              review={image.review}
              size={size}
              boxes={boxes}
              selected={selected}
              loading={loading}
              labeling={labeling}
              editing={editing}
              original={original}
              zoom={zoom}
              color={color}
              labels={labels}
              onError={() =>
                fail("이미지를 읽을 수 없습니다. 다른 사진을 선택해 주세요.")
              }
              onBoxClick={select}
              onSelect={select}
              onChange={reshape}
              onAdd={add}
              onGestureStart={() => {
                gestureActive.current = true;
                gestureRecorded.current = false;
              }}
              onGestureEnd={() => {
                gestureActive.current = false;
              }}
            />
            <div className="zoom-bar" role="toolbar" aria-label="보기 조절">
              {editing && (
                <>
                  <button
                    aria-label="실행 취소"
                    disabled={!image.past.length || !ready}
                    onClick={() => undo()}
                  >
                    ↶
                  </button>
                  <button
                    aria-label="다시 실행"
                    disabled={!image.future.length || !ready}
                    onClick={() => undo(true)}
                  >
                    ↷
                  </button>
                  <span className="divider" />
                </>
              )}
              <button
                aria-label="축소"
                disabled={
                  !ready || scale === null || nextZoom(scale, -1) === scale
                }
                onClick={() => changeZoom(-1)}
              >
                −
              </button>
              <span>{ready && scale !== null ? zoomLabel(scale) : "—"}</span>
              <button
                aria-label="확대"
                disabled={
                  !ready || scale === null || nextZoom(scale, 1) === scale
                }
                onClick={() => changeZoom(1)}
              >
                +
              </button>
              <span className="divider" />
              <button
                aria-pressed={zoom === null}
                onClick={() => setZoom(null)}
              >
                화면에 맞춤
              </button>
              {!editing && (
                <button
                  onClick={() => setOriginal(false)}
                  onPointerDown={(e) => {
                    e.currentTarget.setPointerCapture(e.pointerId);
                    setOriginal(true);
                  }}
                  onPointerUp={() => setOriginal(false)}
                  onPointerCancel={() => setOriginal(false)}
                  onKeyDown={(e) => {
                    if (e.key === " " || e.key === "Enter") {
                      e.preventDefault();
                      setOriginal(true);
                    }
                  }}
                  onKeyUp={() => setOriginal(false)}
                  onBlur={() => setOriginal(false)}
                >
                  <span>원본 보기</span>
                  <kbd>B</kbd>
                </button>
              )}
            </div>
            <KeysHelp />
          </main>
        ) : (
          <main className="idle-canvas">
            <div className="welcome">
              <section className="dropzone-card" aria-label="이미지 넣기">
                <div className="upload-icon">
                  <Logo size={40} />
                </div>
                <h2>스크린샷을 붙여넣으세요</h2>
                <p>
                  {blind
                    ? "자동 탐지 없이 사진마다 직접 라벨을 작성합니다."
                    : hasPii
                      ? "API 키·비밀번호와 이메일·전화번호 등 민감한 정보를 찾아 가립니다."
                      : "API 키·토큰·비밀번호 등 개발 시크릿을 찾아 가립니다."}
                </p>
                <div className="paste-keys">
                  <kbd>Ctrl</kbd>
                  <span>+</span>
                  <kbd>V</kbd>
                  <small>Mac은 ⌘ + V</small>
                </div>
                <p className="file-choice">
                  또는 이미지를 이 창에 끌어다 놓거나{" "}
                  <button
                    className="button"
                    onClick={() => fileInput.current?.click()}
                  >
                    파일 선택
                  </button>
                </p>
                <small>
                  여러 장 선택 가능 · PNG, JPEG, WebP · 한 장당 최대{" "}
                  {config.limits.max_upload_bytes / 1024 / 1024}MB
                </small>
              </section>
              {!blind && (
                <ol className="steps">
                  <li>
                    <b>1</b>
                    <div>
                      사진 선택<small>여러 장도 한 번에</small>
                    </div>
                  </li>
                  <li>
                    <b>2</b>
                    <div>
                      자동 탐지<small>민감한 정보를 찾아서 가림</small>
                    </div>
                  </li>
                  <li>
                    <b>3</b>
                    <div>
                      확인 후 복사<small>놓친 곳은 직접 추가</small>
                    </div>
                  </li>
                </ol>
              )}
              <p className="privacy">
                {blind
                  ? "사진은 이 브라우저에서만 처리됩니다."
                  : "사진은 로컬 서버 메모리에서만 검사하며 저장하지 않습니다."}
                <br />
                내보낸 PNG에서는 원본 메타데이터(EXIF)를 제거합니다.
              </p>
            </div>
          </main>
        )}
        {!image ? (
          <aside className="side-panel" aria-label="탐지 설정">
            {!blind && (
              <>
                <section>
                  <h2>탐지 설정</h2>
                  <p>선택한 모든 사진에 적용됩니다.</p>
                  {offline && (
                    <p>서버 설정을 불러오지 못해 기본값을 사용합니다.</p>
                  )}
                  {!hasPii && (
                    <p>현재 설정에서는 개인정보를 자동 탐지하지 않습니다.</p>
                  )}
                </section>
                <section className="settings-section">
                  <h3>찾을 항목</h3>
                  {(["secret", "pii"] as const)
                    .filter((g) => targets.some((t) => t.group === g))
                    .map((group) => (
                      <div className="target-group" key={group}>
                        <h4>{group === "secret" ? "시크릿" : "개인정보"}</h4>
                        <div className="target-chips">
                          {targets
                            .filter((t) => t.group === group)
                            .map((t) => (
                              <button
                                key={t.label}
                                aria-pressed={
                                  !t.types.every((type) =>
                                    excluded.includes(type),
                                  )
                                }
                                className={group}
                                onClick={() =>
                                  setExcluded((v) =>
                                    t.types.every((type) => v.includes(type))
                                      ? v.filter(
                                          (type) => !t.types.includes(type),
                                        )
                                      : [...new Set([...v, ...t.types])],
                                  )
                                }
                              >
                                <CategoryIcon group={group} />
                                {t.label}
                                <span aria-hidden="true">
                                  {t.types.every((type) =>
                                    excluded.includes(type),
                                  )
                                    ? "−"
                                    : "✓"}
                                </span>
                              </button>
                            ))}
                        </div>
                      </div>
                    ))}
                  <small>
                    선택한 유형의 가림을 적용합니다. 그 외 탐지 후보도 검수
                    목록에 표시됩니다.
                  </small>
                </section>
                <section className="settings-section">
                  <h3>민감도</h3>
                  <Segmented
                    label="민감도"
                    value={preset}
                    options={[
                      { value: "relaxed", label: "최소" },
                      { value: "balanced", label: "균형" },
                      { value: "strict", label: "최대" },
                    ].filter((o) => config.presets.includes(o.value as Preset))}
                    onChange={(v) => setPreset(v as Preset)}
                  />
                  <small>
                    최대: 애매한 후보까지 가림
                    <br />
                    최소: 확실한 것만 가림
                  </small>
                </section>
              </>
            )}
            {maskSettings}
          </aside>
        ) : loading ? (
          <aside className="side-panel" aria-label="탐지 진행" aria-busy="true">
            <h2>{waiting ? "검사 대기 중입니다" : "탐지하고 있습니다"}</h2>
            <p role="status">
              {waiting
                ? "사진을 순서대로 검사하고 있습니다."
                : elapsed >= 5
                  ? "평소보다 오래 걸리고 있습니다. 계속 기다리거나 취소할 수 있습니다."
                  : "이미지에서 민감한 정보를 찾는 중입니다."}
            </p>
            <div className="loading-lines">
              <span />
              <span />
              <span />
            </div>
          </aside>
        ) : !ready ? (
          <aside className="side-panel" aria-label="탐지 오류">
            <h2>검사를 마치지 못했습니다</h2>
            <p>
              다시 시도하거나 새 이미지를 선택해 주세요. 검사 전에는 복사와
              저장을 사용할 수 없습니다.
            </p>
            <button className="button" onClick={retry}>
              검사 다시 시작
            </button>
          </aside>
        ) : labeling ? (
          <BoxList
            key={image.id}
            boxes={boxes}
            selected={selected}
            picked={picked}
            loading={loading}
            labeling={labeling}
            latency={image.latency}
            panel={
              <LabelPanel
                meta={image.meta}
                picked={picked.length}
                canUnlink={canUnlink}
                onMeta={(m) => {
                  annotator.current = m.annotator;
                  changePhoto((p) => ({ ...p, meta: m, labelsDirty: true }));
                }}
                onLink={link}
                onUnlink={unlink}
                onExport={exportLabels}
              />
            }
            onSelect={pick}
            onToggle={toggle}
            onDelete={remove}
            onSetAll={(to) => edit((bs) => setAll(bs, to))}
            onType={(id, type) => update(id, { type })}
            onText={(id, text) => update(id, { text })}
          />
        ) : (
          <ResultPanel
            boxes={boxes}
            selected={selected}
            editing={editing}
            latency={image.latency}
            settings={maskSettings}
            reviewCount={image.review.length}
            onSelect={select}
            onToggle={toggle}
            onDelete={remove}
            onType={(id, type) =>
              edit((bs) =>
                bs.map((b) =>
                  b.spanId === bs.find((x) => x.id === id)?.spanId
                    ? { ...b, type }
                    : b,
                ),
              )
            }
            onAll={(to) => edit((bs) => setAll(bs, to))}
            onEdit={() => setView("edit")}
            onAdd={() => {
              setView("edit");
              if (size)
                add([
                  size[0] * 0.25,
                  size[1] * 0.25,
                  Math.min(132, size[0] * 0.5),
                  Math.min(28, size[1] * 0.5),
                ]);
            }}
          />
        )}
      </div>
      {image && (
        <footer className="advanced">
          <button
            className="text-button"
            aria-pressed={labeling}
            onClick={() => {
              setLabeling((v) => !v);
              setView("edit");
              setPicked([]);
            }}
          >
            평가셋 라벨링 {labeling ? "닫기" : "열기"}
          </button>
        </footer>
      )}
      {dragging && <div className="drop-overlay">여기에 사진을 놓으세요</div>}
      <dialog
        ref={discardDialog}
        aria-labelledby="discard-title"
        aria-describedby="discard-description"
      >
        <h2 id="discard-title">
          {closingPhoto
            ? `${photos.indexOf(closingPhoto) + 1}번 사진을 닫을까요?`
            : photos.length > 1
              ? "모든 사진을 닫을까요?"
              : "다른 사진을 선택하시겠습니까?"}
        </h2>
        <p id="discard-description">
          {closingPhoto
            ? `“${closingPhoto.file.name}”`
            : photos.length > 1
              ? `사진 ${photos.length}장 전체`
              : "작업 중인 사진"}
          의 편집 내용이 사라집니다. 필요한 결과는 먼저 저장해 주세요.
        </p>
        <div className="dialog-actions">
          <button
            className="button"
            autoFocus
            onClick={() => discardDialog.current?.close()}
          >
            취소
          </button>
          <button className="button danger" onClick={closePhotos}>
            {closingPhoto
              ? "이 사진 닫기"
              : photos.length > 1
                ? "전체 닫기"
                : "새 이미지로 이동"}
          </button>
        </div>
      </dialog>
    </div>
  );
}

// 스크린샷 속 한 줄을 단색 막대로 가린 모양
function Logo({ size = 28 }: { size?: number }) {
  return (
    <img
      className="brand-mark"
      src="/pixelclean-logo.png"
      width={size}
      height={size}
      alt=""
    />
  );
}

function ViewNotice({ original }: { original: boolean }) {
  const [visible, setVisible] = useState(true);
  useEffect(() => {
    const timer = setTimeout(() => setVisible(false), 2000);
    return () => clearTimeout(timer);
  }, []);

  return visible ? (
    <div className="canvas-hint view-notice" role="status">
      {original
        ? "원본을 보고 있습니다 · 놓으면 가린 화면으로 돌아갑니다"
        : "내보낼 이미지 미리보기"}
    </div>
  ) : null;
}
