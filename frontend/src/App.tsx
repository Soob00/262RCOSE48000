import { useEffect, useRef, useState } from "react";
import { buildAnnotation, problems, type ScreenMeta } from "./annotation.ts";
import { detect, type LatencyMs, type Preset } from "./api.ts";
import BoxList from "./BoxList.tsx";
import {
  type Box,
  fromResponse,
  linkSpans,
  manualBox,
  moveBy,
  type Rect,
  replaceServerBoxes,
  setAll,
  toggleSpan,
  unlinkBox,
} from "./boxes.ts";
import { download, MASK_COLORS, renderMasked } from "./export.ts";
import LabelPanel from "./LabelPanel.tsx";
import Viewer from "./Viewer.tsx";
import { KeysHelp, MaskSettings, Segmented, TARGETS } from "./Controls.tsx";
import ResultPanel, { BoxEditor } from "./ResultPanel.tsx";
import { typeInfo } from "./taxonomy.ts";

const ACCEPTED = ["image/png", "image/jpeg", "image/webp"];
const MAX_BYTES = 15 * 1024 * 1024; // 백엔드 상한과 같게. GET /meta가 생기면 limits.max_upload_bytes로 바꾼다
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
// ?blind — 레드팀 평가셋 라벨링(docs/REDTEAM_GUIDE.md). 탐지를 부르지 않아 모델 박스가 정답에 섞이지 않는다. 백엔드 없이 돈다
const BLIND = new URLSearchParams(location.search).has("blind");

export default function App() {
  // 이미지는 메모리(object URL)에만 둔다 — 서버·로컬 저장소에 남기지 않는다
  const [image, setImage] = useState<{ file: File; url: string } | null>(null);
  const [size, setSize] = useState<[number, number] | null>(null); // 원본 픽셀 크기 (이미지가 뜬 뒤에 정해진다)
  const [boxes, setBoxes] = useState<Box[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [color, setColor] = useState(() => {
    const v = stored("pixelclean.color", "#000000");
    return MASK_COLORS.some((c) => c.value === v) ? v : "#000000";
  });
  const [preset, setPreset] = useState<Preset>(() => {
    const v = stored("pixelclean.preset", "balanced");
    return v === "strict" || v === "relaxed" ? v : "balanced";
  });
  const [notice, setNotice] = useState<string | null>(null);
  const [latency, setLatency] = useState<
    (LatencyMs & { roundtrip: number }) | null
  >(null);
  const [dragging, setDragging] = useState(false); // 파일을 창 위로 끌고 오는 중
  // 라벨링 모드(평가셋 정답 만들기): 박스마다 타입·값을 적고 화면 정보를 붙여 JSON으로 내보낸다
  const [labeling, setLabeling] = useState(BLIND);
  const [meta, setMeta] = useState<ScreenMeta>({
    file: "",
    screenKind: "",
    conditions: [],
    annotator: "",
  });
  const [picked, setPicked] = useState<string[]>([]);
  const dirty = useRef(false); // 마지막 라벨 내보내기 뒤에 손댄 게 있나 — 새 이미지·탭 닫기 전에 물어본다
  const fileInput = useRef<HTMLInputElement>(null);
  const pending = useRef<AbortController | null>(null);
  const nextManual = useRef(0);
  const nextSpan = useRef(0);
  const [view, setView] = useState<"preview" | "edit">("preview");
  useEffect(() => {
    const sync = () => setView(location.hash === "#edit" ? "edit" : "preview");
    window.addEventListener("hashchange", sync);
    return () => window.removeEventListener("hashchange", sync);
  }, []);
  const [labels, setLabels] = useState(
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
  const [zoom, setZoom] = useState<number | null>(null);
  const [elapsed, setElapsed] = useState(0);
  const [ready, setReady] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [past, setPast] = useState<Box[][]>([]);
  const [future, setFuture] = useState<Box[][]>([]);
  const gestureActive = useRef(false);
  const gestureRecorded = useRef(false);
  const discardDialog = useRef<HTMLDialogElement>(null);
  const discardAction = useRef<(() => void) | null>(null);
  const toastTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => {
    try {
      localStorage.setItem("pixelclean.color", color);
      localStorage.setItem("pixelclean.labels", String(labels));
      localStorage.setItem("pixelclean.preset", preset);
      localStorage.setItem("pixelclean.theme", theme);
      localStorage.setItem("pixelclean.excluded", JSON.stringify(excluded));
    } catch {
      /* Private browsing may disable settings storage. */
    }
    document.documentElement.dataset.theme = theme;
  }, [color, labels, preset, theme, excluded]);
  useEffect(() => {
    if (!loading) return;
    setElapsed(0);
    const timer = setInterval(() => setElapsed((v) => v + 1), 1000);
    return () => clearInterval(timer);
  }, [loading]);
  useEffect(
    () => () => {
      pending.current?.abort();
      if (toastTimer.current) clearTimeout(toastTimer.current);
    },
    [],
  );
  function guard(action: () => void, alwaysConfirm = false) {
    if (alwaysConfirm || (dirty.current && labeling)) {
      discardAction.current = action;
      discardDialog.current?.showModal();
    } else action();
  }
  function reset() {
    guard(() => {
      pending.current?.abort();
      setImage(null);
      setSize(null);
      setBoxes([]);
      setSelected(null);
      setLoading(false);
      setReady(false);
      setError(null);
      setPast([]);
      setFuture([]);
      setOriginal(false);
      dirty.current = false;
    }, true);
  }
  function undo(redo = false) {
    const source = redo ? future : past;
    if (!source.length) return;
    setBoxes(source[source.length - 1]);
    if (redo) {
      setFuture(source.slice(0, -1));
      setPast((p) => [...p, boxes].slice(-50));
    } else {
      setPast(source.slice(0, -1));
      setFuture((p) => [...p, boxes].slice(-50));
    }
    dirty.current = true;
  }
  function changeZoom(delta: number) {
    const steps = [0.25, 0.5, 0.75, 1, 1.5, 2, 3];
    const current = zoom ?? 1;
    setZoom(
      delta > 0
        ? (steps.find((v) => v > current) ?? 3)
        : ([...steps].reverse().find((v) => v < current) ?? 0.25),
    );
  }

  function open(file: File) {
    if (!ACCEPTED.includes(file.type))
      return setError("PNG, JPEG, WebP 이미지만 넣을 수 있습니다.");
    if (file.size > MAX_BYTES)
      return setError("이미지가 너무 큽니다 (최대 15MB).");
    if (labeling && dirty.current) {
      guard(() => {
        dirty.current = false;
        open(file);
      });
      return;
    }
    setImage({ file, url: URL.createObjectURL(file) });
    setSize(null);
    setView("preview");
    setOriginal(false);
    setZoom(null);
    setReady(false);
    setPast([]);
    setFuture([]);
    setBoxes([]); // 새 이미지면 수동 추가 박스도 비운다
    setPicked([]);
    setMeta((m) => ({ ...m, file: file.name, screenKind: "", conditions: [] })); // 작성자는 이미지가 바뀌어도 그대로
    dirty.current = false;
    if (BLIND) setReady(true); // 탐지 없이 바로 라벨링 — 검사 완료 화면(ready)을 거쳐야 라벨 패널이 뜬다
    else run(file, preset);
  }

  // 탐지 요청. 응답이 오면 서버 박스를 새 결과로 바꾸고 수동 추가 박스는 남긴다
  async function run(file: File, p: Preset) {
    pending.current?.abort(); // 앞 요청의 응답이 늦게 와서 새 결과를 덮어쓰는 것을 막는다
    const ctrl = (pending.current = new AbortController());
    setSelected(null);
    setError(null);
    setLatency(null);
    setLoading(true);
    setReady(false);
    try {
      const t0 = performance.now();
      const res = await detect(file, p, ctrl.signal);
      if (!ctrl.signal.aborted) {
        setBoxes((bs) =>
          replaceServerBoxes(
            bs,
            fromResponse(res.boxes).map((b) => ({
              ...b,
              masked:
                typeInfo(b.type).group !== "aux" && !excluded.includes(b.type),
            })),
          ),
        );
        setReady(true);
        setPast([]);
        setFuture([]);
        // 왕복 = 업로드 + 서버 처리 + 응답 받기. 사용자가 실제로 기다린 시간이다
        setLatency({ ...res.latency_ms, roundtrip: performance.now() - t0 });
      }
    } catch (e) {
      if (!ctrl.signal.aborted)
        setError(e instanceof Error ? e.message : String(e));
    } finally {
      if (pending.current === ctrl) setLoading(false);
    }
  }

  // 이미지를 바꾸면 이전 object URL을 해제한다
  useEffect(
    () => () => {
      if (image) URL.revokeObjectURL(image.url);
    },
    [image],
  );

  // 붙여넣기(Ctrl+V)와 드래그 앤 드롭은 화면 어디서나 받는다
  useEffect(() => {
    const onPaste = (e: ClipboardEvent) => {
      if ((e.target as HTMLElement).matches?.("input, textarea")) return; // 라벨 값 입력칸에 붙여넣는 중
      const file = e.clipboardData?.files[0];
      if (file) {
        e.preventDefault();
        open(file);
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
      if (e.dataTransfer?.types.includes("Files")) setDragging(true);
    };
    const onDragLeave = (e: DragEvent) => {
      if (!e.relatedTarget) setDragging(false); // 창 밖으로 나갔을 때만 (안쪽 요소 사이 이동은 무시)
    };
    const onDrop = (e: DragEvent) => {
      e.preventDefault();
      setDragging(false);
      const file = e.dataTransfer?.files[0];
      if (file) open(file);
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

  // 라벨을 적다가 탭을 닫으면 물어본다
  useEffect(() => {
    if (!labeling) return;
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      if (dirty.current) e.preventDefault();
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, [labeling]);

  // 사용자가 박스를 고치는 모든 경로 — 서버 응답으로 바뀌는 것(run)과 구분해 dirty를 남긴다
  const edit = (fn: (bs: Box[]) => Box[]) => {
    dirty.current = true;
    if (!gestureActive.current || !gestureRecorded.current) {
      setPast((p) => [...p, boxes].slice(-50));
      setFuture([]);
      gestureRecorded.current = true;
    }
    setBoxes(fn);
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
  const canExport =
    image !== null && ready && size !== null && !loading && !exporting;
  const done = (what: string) => {
    setNotice(`${what} (박스 ${masked}개 가림)`);
    if (toastTimer.current) clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(() => setNotice(null), 3000);
  };
  async function save() {
    if (!image || !canExport) return;
    setExporting(true);
    try {
      download(
        await renderMasked(image.file, boxes, color, labels),
        `pixelclean-${new Date().toISOString().replace(/[:.]/g, "-")}.png`,
      );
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
    if (!image || !size) return;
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
    dirty.current = false;
    setNotice(`라벨 JSON을 저장했습니다 (박스 ${boxes.length}개)`);
    if (toastTimer.current) clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(() => setNotice(null), 3000);
  }

  // 키보드: Delete 삭제, Esc 선택 해제, 방향키 1px 이동(Shift 10px), Space 켜고 끄기
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (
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
      if (!image || loading) return;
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
      onColor={setColor}
      onLabels={() => setLabels((v) => !v)}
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
            <small>{size ? `${size[0]} × ${size[1]}` : "이미지 읽는 중"}</small>
          </div>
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
              <button className="button ghost" onClick={reset}>
                새 이미지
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
        accept={ACCEPTED.join(",")}
        hidden
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (file) open(file);
          e.target.value = "";
        }}
      />
      {notice && (
        <div className="toast" role="status">
          {notice}
        </div>
      )}
      {error && (
        <div className="error" role="alert">
          <span>{error}</span>
          {image && !ready && (
            <button className="button" onClick={() => run(image.file, preset)}>
              다시 시도
            </button>
          )}
          <button
            className="icon-button"
            aria-label="오류 닫기"
            onClick={() => setError(null)}
          >
            ×
          </button>
        </div>
      )}
      <div className="workspace">
        {image ? (
          <main className="canvas-area">
            <div className="canvas-hint">
              {loading
                ? elapsed >= 5
                  ? "평소보다 오래 걸리고 있습니다."
                  : elapsed >= 2
                    ? "조금만 더 기다려 주세요"
                    : "민감정보를 검사하고 있습니다…"
                : original
                  ? "원본을 보고 있습니다 · 놓으면 가린 화면으로 돌아갑니다"
                  : editing
                    ? "빈 곳 드래그: 박스 추가 · 박스 클릭: 선택 · 모서리: 크기 조절"
                    : "내보낼 이미지 미리보기"}
              {loading && (
                <button
                  className="text-button"
                  onClick={() => {
                    pending.current?.abort();
                    setLoading(false);
                    setError(
                      "검사를 취소했습니다. 다시 시도하거나 새 이미지를 선택해 주세요.",
                    );
                  }}
                >
                  취소
                </button>
              )}
            </div>
            <Viewer
              editor={
                !labeling && selectedBox ? (
                  <BoxEditor
                    active={selectedBox}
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
                    onRect={reshape}
                    onToggle={toggle}
                  />
                ) : null
              }
              key={image.url}
              url={image.url}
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
              onLoad={setSize}
              onError={() => {
                pending.current?.abort();
                setLoading(false);
                setReady(false);
                setError(
                  "이미지를 읽을 수 없습니다. 다른 이미지를 선택해 주세요.",
                );
              }}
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
                    disabled={!past.length || loading}
                    onClick={() => undo()}
                  >
                    ↶
                  </button>
                  <button
                    aria-label="다시 실행"
                    disabled={!future.length || loading}
                    onClick={() => undo(true)}
                  >
                    ↷
                  </button>
                  <span className="divider" />
                </>
              )}
              <button aria-label="축소" onClick={() => changeZoom(-1)}>
                −
              </button>
              <span>{zoom ? `${Math.round(zoom * 100)}%` : "맞춤"}</span>
              <button aria-label="확대" onClick={() => changeZoom(1)}>
                +
              </button>
              <span className="divider" />
              <button onClick={() => setZoom(null)}>화면에 맞춤</button>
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
                  <span>원본 보기</span><kbd>B</kbd>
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
                  API 키·토큰·비밀번호와 전화번호·이메일 같은
                  <br className="desktop-break" /> 개인정보를 찾아 단색으로
                  가립니다.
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
                <small>PNG · JPEG · WebP, 최대 15MB</small>
              </section>
              <ol className="steps">
                <li>
                  <b>1</b>
                  <div>
                    붙여넣기<small>스크린샷 한 장이면 충분</small>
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
              <p className="privacy">
                이미지는 저장하지 않습니다. 로컬 서버 메모리에서 처리하며,
                <br />
                내보낸 PNG에서는 원본 메타데이터(EXIF)를 제거합니다.
              </p>
            </div>
          </main>
        )}
        {!image ? (
          <aside className="side-panel" aria-label="탐지 설정">
            <section>
              <h2>탐지 설정</h2>
              <p>다음 이미지부터 적용됩니다</p>
            </section>
            <section className="settings-section">
              <h3>찾을 항목</h3>
              {["secret", "pii"].map((group) => (
                <div className="target-group" key={group}>
                  <h4>{group === "secret" ? "시크릿" : "개인정보"}</h4>
                  <div className="target-chips">
                    {TARGETS.filter((t) => t.group === group).map((t) => (
                      <button
                        key={t.label}
                        aria-pressed={
                          !t.types.every((type) => excluded.includes(type))
                        }
                        className={group}
                        onClick={() =>
                          setExcluded((v) =>
                            t.types.every((type) => v.includes(type))
                              ? v.filter((type) => !t.types.includes(type))
                              : [...new Set([...v, ...t.types])],
                          )
                        }
                      >
                        <i />
                        {t.label}
                        <span aria-hidden="true">
                          {t.types.every((type) => excluded.includes(type))
                            ? "−"
                            : "✓"}
                        </span>
                      </button>
                    ))}
                  </div>
                </div>
              ))}
              <small>
                선택한 유형의 가림을 적용합니다. 그 외 탐지 후보도 검수 목록에
                표시됩니다.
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
                ]}
                onChange={(v) => setPreset(v as Preset)}
              />
              <small>
                최대: 애매한 후보까지 가림
                <br />
                최소: 확실한 것만 가림
              </small>
            </section>
            {maskSettings}
          </aside>
        ) : loading ? (
          <aside className="side-panel" aria-label="탐지 진행" aria-busy="true">
            <h2>탐지하고 있습니다</h2>
            <p role="status">
              {elapsed >= 5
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
            <button className="button" onClick={() => run(image.file, preset)}>
              검사 다시 시작
            </button>
          </aside>
        ) : labeling ? (
          <BoxList
            boxes={boxes}
            selected={selected}
            picked={picked}
            loading={loading}
            labeling={labeling}
            latency={latency}
            panel={
              <LabelPanel
                meta={meta}
                picked={picked.length}
                canUnlink={canUnlink}
                onMeta={(m) => {
                  dirty.current = true;
                  setMeta(m);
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
            latency={latency}
            settings={maskSettings}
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
            onRect={reshape}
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
      {dragging && <div className="drop-overlay">놓으면 바로 검사합니다</div>}
      <dialog ref={discardDialog} aria-labelledby="discard-title" aria-describedby="discard-description">
        <h2 id="discard-title">다른 사진을 선택하시겠습니까?</h2>
        <p id="discard-description">현재 작업 중인 사진에서 벗어나면 편집한 내용이 사라집니다. 필요한 결과는 먼저 저장해 주세요.</p>
        <div className="dialog-actions">
          <button
            className="button"
            autoFocus
            onClick={() => discardDialog.current?.close()}
          >
            취소
          </button>
          <button
            className="button danger"
            onClick={() => {
              discardDialog.current?.close();
              dirty.current = false;
              discardAction.current?.();
            }}
          >
            새 이미지로 이동
          </button>
        </div>
      </dialog>
    </div>
  );
}

// 스크린샷 속 한 줄을 단색 막대로 가린 모양
function Logo({ size = 22 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true">
      <rect
        x="2.5"
        y="3.5"
        width="19"
        height="17"
        rx="3"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.6"
      />
      <rect
        x="6"
        y="7.6"
        width="7"
        height="1.8"
        rx="0.9"
        fill="currentColor"
        opacity="0.5"
      />
      <rect
        x="6"
        y="11.2"
        width="12"
        height="3.4"
        rx="0.6"
        fill="var(--accent)"
      />
      <rect
        x="6"
        y="16.4"
        width="9"
        height="1.8"
        rx="0.9"
        fill="currentColor"
        opacity="0.5"
      />
    </svg>
  );
}
