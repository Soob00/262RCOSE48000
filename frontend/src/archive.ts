import { Zip, ZipPassThrough } from "fflate";
import { renderMasked } from "./export.ts";
import type { Photo } from "./photos.ts";

export async function renderArchive(
  photos: readonly Photo[],
  onProgress: (done: number) => void,
): Promise<Blob> {
  const ready = photos.every(
    ({ status, size }) =>
      status === "ready" &&
      size?.length === 2 &&
      size.every((n) => Number.isSafeInteger(n) && n > 0),
  );
  if (!photos.length || !ready) {
    throw new Error("검사를 마친 사진만 ZIP으로 저장할 수 있습니다.");
  }

  // fflate의 ZIP32 한계를 넘기면 파일 수나 오프셋이 잘리므로 저장을 중단한다.
  const tooLarge = "ZIP 저장 한도를 넘었습니다. 사진을 나눠 저장해 주세요.";
  if (photos.length >= 0xffff) throw new Error(tooLarge);
  const parts: Blob[] = [];
  let bytes = 0;
  const zip = new Zip((error, chunk) => {
    if (error) throw error;
    bytes += chunk.length;
    if (bytes >= 0xffffffff) throw new Error(tooLarge);
    parts.push(new Blob([chunk]));
  });

  // 한 장씩 가린 뒤 이미 압축된 PNG를 그대로 담는다.
  for (const [index, photo] of photos.entries()) {
    const png = await renderMasked(
      photo.file,
      photo.boxes,
      photo.color,
      photo.labels,
    );
    const number = String(index + 1).padStart(3, "0");
    const entry = new ZipPassThrough(`pixelclean-${number}.png`);
    entry.mtime = new Date(1980, 0, 1);
    zip.add(entry);
    entry.push(new Uint8Array(await png.arrayBuffer()), true);
    onProgress(index + 1);
  }
  zip.end();
  return new Blob(parts, { type: "application/zip" });
}
