import { useLayoutEffect, useRef } from "react";
import { drawMasks } from "./export.ts";
import type { Photo } from "./photos.ts";

// 여러 장을 한꺼번에 표시해도 원본 크기 비트맵은 한 번에 한 장만 연다.
let queue = Promise.resolve();

function paint(
  canvas: HTMLCanvasElement,
  bitmap: ImageBitmap,
  { boxes, color, labels }: Pick<Photo, "boxes" | "color" | "labels">,
) {
  const { width, height } = bitmap;
  const source = document.createElement("canvas");
  source.width = width;
  source.height = height;
  try {
    // 먼저 원본 픽셀을 가린 뒤 축소해야 경계에 민감한 정보가 섞이지 않는다.
    const ctx = source.getContext("2d")!;
    ctx.drawImage(bitmap, 0, 0);
    drawMasks(ctx, boxes, color, labels);

    const scale = Math.min(104 / width, 80 / height, 1);
    canvas.width = Math.max(1, Math.round(width * scale));
    canvas.height = Math.max(1, Math.round(height * scale));
    canvas
      .getContext("2d")!
      .drawImage(source, 0, 0, canvas.width, canvas.height);
  } finally {
    source.width = 0;
  }
}

export default function PhotoThumbnail({ photo }: { photo: Photo }) {
  const { file, boxes, color, labels } = photo;
  const ref = useRef<HTMLCanvasElement>(null);
  useLayoutEffect(() => {
    const canvas = ref.current!;
    canvas.width = 0;
    let revision = 0;
    let timer: number;

    function schedule(visible: boolean) {
      const request = ++revision;
      window.clearTimeout(timer);
      if (!visible) return;

      // 드래그가 멈추면 마지막 편집 상태만 그린다.
      timer = window.setTimeout(() => {
        queue = queue
          .then(async () => {
            if (request !== revision) return;
            const bitmap = await createImageBitmap(file);
            try {
              if (request !== revision) return;
              paint(canvas, bitmap, { boxes, color, labels });
              observer?.disconnect();
            } finally {
              bitmap.close();
            }
          })
          .catch(() => {
            // 썸네일 생성에 실패해도 원본을 대신 노출하지 않는다.
          });
      }, 120);
    }

    const observer =
      typeof IntersectionObserver === "undefined"
        ? null
        : new IntersectionObserver(([entry]) => schedule(entry.isIntersecting));
    if (observer) observer.observe(canvas);
    else schedule(true);
    return () => {
      observer?.disconnect();
      observer?.takeRecords();
      schedule(false);
    };
  }, [file, boxes, color, labels]);

  return <canvas className="photo-thumb" ref={ref} aria-hidden="true" />;
}
