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

// 원본을 새 캔버스에 다시 그리고 켜진 박스를 단색으로 칠해 PNG로 새로 인코딩한다.
// 원본 파일 바이트를 쓰지 않으므로 메타데이터·잘린 영역(aCropalypse)이 따라 나가지 않는다.
// ponytail: EXIF 회전이 있는 JPEG는 브라우저가 돌려서 그리지만 백엔드 박스는 회전 전 좌표다 — 스크린샷엔 거의 없다. 휴대폰 사진을 받게 되면 맞출 것
export function drawMasks(
  ctx: CanvasRenderingContext2D,
  boxes: Box[],
  color: string,
  labels: boolean,
) {
  const seen = new Set<string>();
  for (const b of boxes) {
    if (!b.masked) continue;
    const [x, y, w, h] = pixelRect([
      b.box[0] - 3,
      b.box[1] - 3,
      b.box[2] + 6,
      b.box[3] + 6,
    ]);
    ctx.fillStyle = color;
    ctx.fillRect(x, y, w, h);
    if (labels && !seen.has(b.spanId) && h >= 14) {
      ctx.save();
      ctx.beginPath();
      ctx.rect(x, y, w, h);
      ctx.clip();
      ctx.fillStyle = color === "#000000" ? "#ffffff" : "#000000";
      ctx.font = `600 ${Math.min(13, Math.round(h * 0.5))}px "Malgun Gothic", sans-serif`;
      ctx.textBaseline = "middle";
      ctx.fillText(
        `[${typeInfo(b.type).label}]`,
        x + 8,
        y + h / 2,
        Math.max(1, w - 16),
      );
      ctx.restore();
    }
    seen.add(b.spanId);
  }
}

export async function renderMasked(
  file: Blob,
  boxes: Box[],
  color: string,
  labels = false,
): Promise<Blob> {
  const bitmap = await createImageBitmap(file);
  const canvas = document.createElement("canvas");
  canvas.width = bitmap.width;
  canvas.height = bitmap.height;
  const ctx = canvas.getContext("2d")!;
  ctx.drawImage(bitmap, 0, 0);
  bitmap.close();
  drawMasks(ctx, boxes, color, labels);
  return new Promise((resolve, reject) =>
    canvas.toBlob(
      (blob) =>
        blob ? resolve(blob) : reject(new Error("PNG를 만들지 못했습니다.")),
      "image/png",
    ),
  );
}

export function download(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 30_000); // 다운로드가 시작되기 전에 해제되지 않게 넉넉히 둔다
}
