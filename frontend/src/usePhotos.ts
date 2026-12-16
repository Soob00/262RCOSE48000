import { useCallback, useEffect, useState } from "react";
import type { Preset } from "./api.ts";
import { completeScan, nextScan, scanPhoto, type Photo } from "./photos.ts";

export function usePhotos(
  maxPixels: number,
  preset: Preset,
  excluded: string[],
  blind: boolean,
) {
  const [photos, setPhotos] = useState<Photo[]>([]);
  const updatePhoto = useCallback((id: number, update: (p: Photo) => Photo) => {
    setPhotos((list) => list.map((p) => (p.id === id ? update(p) : p)));
  }, []);

  // 서버의 분석 작업자는 하나다. 선택한 사진과 독립적으로 한 건씩 처리한다.
  // 취소·삭제·전체 초기화로 작업 ID가 바뀌면 요청도 중단하고 늦은 응답을 버린다.
  const next = nextScan(photos);
  const id = next?.id;
  const file = next?.file;
  useEffect(() => {
    if (id === undefined || !file) return;
    const ctrl = new AbortController();
    updatePhoto(id, (p) => ({ ...p, status: "scanning" }));
    scanPhoto(file, maxPixels, preset, excluded, blind, ctrl.signal).then(
      (result) => {
        if (!ctrl.signal.aborted)
          updatePhoto(id, (p) => completeScan(p, result));
      },
      (err: unknown) => {
        if (ctrl.signal.aborted) return;
        const error = err instanceof Error ? err.message : String(err);
        updatePhoto(id, (p) =>
          p.status === "scanning" ? { ...p, status: "failed", error } : p,
        );
      },
    );
    return () => ctrl.abort();
  }, [id, file, maxPixels, preset, excluded, blind, updatePhoto]);

  return { photos, setPhotos, updatePhoto };
}
