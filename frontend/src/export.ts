import type { Box, Rect } from "./boxes.ts";
import { typeInfo } from "./taxonomy.ts";

// 가림은 단색만 쓴다 — 블러·모자이크·픽셀화는 복원 공격 대상이다(FRONTEND_REQUEST 5절)
export const MASK_COLORS = [
  { label: "검정", value: "#000000" },
  { label: "흰색", value: "#ffffff" },
  { label: "회색", value: "#808080" },
];

// 바깥쪽 정수 픽셀로 넓힌다. 소수 좌표로 칠하면 가장자리 픽셀이 반투명하게 섞여 글자 조각이 비친다
export function pixelRect([x, y, w, h]: Rect): Rect {
  const x0 = Math.floor(x);
  const y0 = Math.floor(y);
  return [x0, y0, Math.ceil(x + w) - x0, Math.ceil(y + h) - y0];
}

// 개인 키의 영역 박스가 줄 박스와 겹치므로 모든 가림을 마친 뒤 스팬마다 한 번만 라벨을 그린다.
export function drawMasks(
  ctx: CanvasRenderingContext2D,
  boxes: Box[],
  color: string,
  labels: boolean,
) {
  const targets = new Map<string, { type: string; rect: Rect }>();
  ctx.fillStyle = color;
  for (const b of boxes) {
    if (!b.masked) continue;
    const rect = pixelRect([
      b.box[0] - 3,
      b.box[1] - 3,
      b.box[2] + 6,
      b.box[3] + 6,
    ]);
    ctx.fillRect(...rect);
    if (!labels || rect[3] < 14) continue;
    const previous = targets.get(b.spanId);
    if (!previous || rect[2] > previous.rect[2])
      targets.set(b.spanId, { type: b.type, rect });
  }
  for (const {
    type,
    rect: [x, y, w, h],
  } of targets.values()) {
    ctx.save();
    ctx.beginPath();
    ctx.rect(x, y, w, h);
    ctx.clip();
    ctx.fillStyle = color === "#000000" ? "#ffffff" : "#000000";
    ctx.font = `600 ${Math.min(13, Math.round(h * 0.5))}px "Malgun Gothic", sans-serif`;
    ctx.textBaseline = "middle";
    const inset = Math.min(8, w / 8);
    ctx.fillText(
      `[${typeInfo(type).label}]`,
      x + inset,
      y + h / 2,
      w - inset * 2,
    );
    ctx.restore();
  }
}

// 계약 1.4의 박스와 createImageBitmap은 모두 EXIF 방향을 적용한 픽셀 기준이다.
// 새 캔버스에 그려 PNG로 인코딩하므로 원본 메타데이터·잘린 영역이 따라 나가지 않는다.
export async function renderMasked(
  file: Blob,
  boxes: Box[],
  color: string,
  labels = false,
): Promise<Blob> {
  const canvas = document.createElement("canvas");
  try {
    const bitmap = await createImageBitmap(file);
    try {
      canvas.width = bitmap.width;
      canvas.height = bitmap.height;
      const ctx = canvas.getContext("2d");
      if (!ctx) throw new Error("가린 이미지를 그릴 수 없습니다.");
      ctx.drawImage(bitmap, 0, 0);
      drawMasks(ctx, boxes, color, labels);
    } finally {
      bitmap.close();
    }
    return await new Promise<Blob>((resolve, reject) =>
      canvas.toBlob(
        (blob) =>
          blob ? resolve(blob) : reject(new Error("PNG를 만들지 못했습니다.")),
        "image/png",
      ),
    );
  } finally {
    // ZIP에 여러 장을 담을 때 다음 사진을 열기 전에 캔버스 메모리를 반납한다.
    canvas.width = 0;
  }
}

export function download(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 30_000); // 다운로드가 시작되기 전에 해제되지 않게 넉넉히 둔다
}
