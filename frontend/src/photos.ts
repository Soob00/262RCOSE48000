import type { ScreenMeta } from "./annotation.ts";
import { detect, type LatencyMs, type Preset, type ServerMeta } from "./api.ts";
import {
  fromResponse,
  replaceServerBoxes,
  type Box,
  type Rect,
} from "./boxes.ts";

export interface Photo {
  id: number;
  file: File;
  status: "waiting" | "scanning" | "ready" | "failed";
  error: string | null;
  size: [number, number] | null;
  latency: (LatencyMs & { roundtrip: number }) | null;
  review: Rect[];
  boxes: Box[];
  past: Box[][];
  future: Box[][];
  meta: ScreenMeta;
  labelsDirty: boolean;
  color: string;
  labels: boolean;
  saved: Pick<Photo, "boxes" | "color" | "labels"> | null;
}

export function newPhoto(
  id: number,
  file: File,
  annotator: string,
  color: string,
  labels: boolean,
): Photo {
  return {
    id,
    file,
    status: "waiting",
    error: null,
    size: null,
    latency: null,
    review: [],
    boxes: [],
    past: [],
    future: [],
    labelsDirty: false,
    color,
    labels,
    saved: null,
    meta: { file: file.name, screenKind: "", conditions: [], annotator },
  };
}

export function needsReviewBox(box: Box) {
  return (
    box.reason === "needs_review" ||
    (box.confidence !== null && box.confidence < 0.7)
  );
}

// 편집과 실행 취소는 기존 배열을 바꾸지 않는다. 내보내기를 시작한 시점의
// 배열과 설정을 기억해 저장 도중 편집한 사진이나 새로 추가한 사진을 구분한다.
export function markSaved(current: Photo[], exported: Photo[]) {
  const snapshots = new Map(exported.map((p) => [p.id, p]));
  return current.map((photo) => {
    const snapshot = snapshots.get(photo.id);
    if (!snapshot) return photo;
    const { boxes, color, labels } = snapshot;
    return { ...photo, saved: { boxes, color, labels } };
  });
}

export function saveLabel({ status, saved, boxes, color, labels }: Photo) {
  if (status !== "ready" || !saved) return "";
  return saved.boxes === boxes &&
    saved.color === color &&
    saved.labels === labels
    ? "저장 완료"
    : "저장 후 수정";
}

export function validateFiles(files: File[], config: ServerMeta) {
  const { formats, limits } = config;
  const valid = files.filter(
    (f) => formats.includes(f.type) && f.size <= limits.max_upload_bytes,
  );
  const skipped = files.length - valid.length;
  const maxMB = limits.max_upload_bytes / 1024 / 1024;
  const warning = skipped
    ? `${skipped}개 파일을 제외했습니다. PNG, JPEG, WebP 이미지만 한 장당 최대 ${maxMB}MB까지 넣을 수 있습니다.`
    : null;
  return { valid, warning };
}

// 한 번의 드래그는 포인터가 움직인 횟수와 무관하게 한 단계다.
export function editBoxes(
  photo: Photo,
  change: (boxes: Box[]) => Box[],
  record: boolean,
  labeling = false,
): Photo {
  return {
    ...photo,
    boxes: change(photo.boxes),
    labelsDirty: photo.labelsDirty || labeling,
    past: record ? [...photo.past, photo.boxes].slice(-50) : photo.past,
    future: [],
  };
}

export function undoEdit(photo: Photo, redo: boolean, labeling = false): Photo {
  const source = redo ? photo.future : photo.past;
  if (!source.length) return photo;
  return {
    ...photo,
    boxes: source[source.length - 1],
    labelsDirty: photo.labelsDirty || labeling,
    past: redo
      ? [...photo.past, photo.boxes].slice(-50)
      : photo.past.slice(0, -1),
    future: redo
      ? photo.future.slice(0, -1)
      : [...photo.future, photo.boxes].slice(-50),
  };
}

// 선택한 사진을 바꿔도 진행 중인 검사를 끝낸 뒤 다음 사진으로 넘어간다.
export function nextScan(photos: Photo[]) {
  return (
    photos.find((p) => p.status === "scanning") ??
    photos.find((p) => p.status === "waiting")
  );
}

export async function scanPhoto(
  file: File,
  maxPixels: number,
  preset: Preset,
  excluded: string[],
  blind: boolean,
  signal: AbortSignal,
): Promise<Pick<Photo, "size" | "boxes" | "review" | "latency">> {
  // naturalWidth는 DPI에 따라 달라진다. 내보내기와 동일한 디코더로 확인한다.
  const bitmap = await createImageBitmap(file).catch(() => {
    throw new Error("이미지를 읽을 수 없습니다. 다른 사진을 선택해 주세요.");
  });
  const size: [number, number] = [bitmap.width, bitmap.height];
  bitmap.close();
  signal.throwIfAborted();
  if (size[0] * size[1] > maxPixels)
    throw new Error(
      "해상도가 너무 높습니다. 이미지를 줄인 뒤 다시 시도해 주세요.",
    );
  if (blind) return { size, boxes: [], review: [], latency: null };

  const start = performance.now();
  const response = await detect(file, preset, signal);
  signal.throwIfAborted();
  if (
    size[0] !== response.image_size?.[0] ||
    size[1] !== response.image_size?.[1]
  )
    throw new Error(
      "서버와 브라우저가 읽은 이미지 크기가 다릅니다. 사진을 PNG로 변환한 뒤 다시 시도해 주세요.",
    );
  return {
    size,
    boxes: fromResponse(response.boxes, excluded),
    review: (response.review ?? []).map((r) => r.box),
    latency: { ...response.latency_ms, roundtrip: performance.now() - start },
  };
}

export function completeScan(
  photo: Photo,
  result: Awaited<ReturnType<typeof scanPhoto>>,
): Photo {
  if (photo.status !== "scanning") return photo;
  return {
    ...photo,
    ...result,
    status: "ready",
    error: null,
    boxes: replaceServerBoxes(photo.boxes, result.boxes),
    past: [],
    future: [],
  };
}
