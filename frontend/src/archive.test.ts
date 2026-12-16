import assert from "node:assert/strict";
import { test, type TestContext } from "node:test";
import { unzipSync } from "fflate";
import { renderArchive } from "./archive.ts";
import { manualBox } from "./boxes.ts";
import { newPhoto, type Photo } from "./photos.ts";

function photo(id: number): Photo {
  const file = new File([`original-${id}`], "private.png", {
    type: "image/png",
  });
  return {
    ...newPhoto(id, file, "tester", id === 1 ? "#000000" : "#ffffff", id === 2),
    status: "ready",
    size: [64, 64],
    boxes: [manualBox("box", [10 * id, 10, 18, 12])],
  };
}

// 실제 renderMasked를 거쳐 캔버스에 그린 내용을 PNG 대신 담아 확인한다.
function mockCanvas(t: TestContext, failAt?: number) {
  const events: (File | number)[] = [];
  let renders = 0;
  Object.assign(globalThis, {
    createImageBitmap: async (file: File) => {
      events.push(file);
      return { width: 64, height: 64, close() {} };
    },
    document: {
      createElement() {
        const marks: unknown[] = [];
        return {
          getContext: () => ({
            fillStyle: "",
            fillRect(...rect: number[]) {
              marks.push(this.fillStyle, rect);
            },
            fillText(text: string) {
              marks.push(text);
            },
            drawImage() {},
            save() {},
            beginPath() {},
            rect() {},
            clip() {},
            restore() {},
          }),
          toBlob(callback: BlobCallback, type: string) {
            assert.equal(type, "image/png");
            callback(
              ++renders === failAt ? null : new Blob([JSON.stringify(marks)]),
            );
          },
        };
      },
    },
  });
  t.after(() => {
    Reflect.deleteProperty(globalThis, "createImageBitmap");
    Reflect.deleteProperty(globalThis, "document");
  });
  return { events, progress: (done: number) => events.push(done) };
}

test("동명 사진도 한 장씩 각자의 영역·색·라벨을 적용하고 원본 이름 없이 저장한다", async (t) => {
  const { events, progress } = mockCanvas(t);
  const a = photo(1),
    b = photo(2);
  const zip = await renderArchive([a, b], progress);
  assert.deepEqual(events, [a.file, 1, b.file, 2]);
  assert.equal(zip.type, "application/zip");
  const bytes = new Uint8Array(await zip.arrayBuffer());
  assert.doesNotMatch(
    new TextDecoder().decode(bytes),
    /private|original|tester/,
  );
  const files = unzipSync(bytes);
  assert.deepEqual(Object.keys(files), [
    "pixelclean-001.png",
    "pixelclean-002.png",
  ]);
  assert.deepEqual(
    Object.values(files).map((data) =>
      JSON.parse(new TextDecoder().decode(data)),
    ),
    [
      ["#000000", [7, 7, 24, 18]],
      ["#ffffff", [17, 7, 24, 18], "[수동 추가]"],
    ],
  );
});

test("목록이 비었거나 준비되지 않은 사진이 있으면 첫 렌더링 전에 거부한다", async (t) => {
  const { events, progress } = mockCanvas(t);
  const a = photo(1);
  await assert.rejects(renderArchive([], progress), /검사/);
  for (const status of ["waiting", "scanning", "failed"] as const) {
    await assert.rejects(
      renderArchive([a, { ...a, status }], progress),
      /검사/,
    );
  }
  await assert.rejects(
    renderArchive([a, { ...a, size: null }], progress),
    /검사/,
  );
  await assert.rejects(
    renderArchive([a, { ...a, size: [0, 12] }], progress),
    /검사/,
  );
  assert.deepEqual(events, []);
});

test("중간에 PNG 생성이 실패하면 부분 ZIP을 반환하거나 다음 사진을 처리하지 않는다", async (t) => {
  const { events, progress } = mockCanvas(t, 2);
  const a = photo(1),
    b = photo(2);
  await assert.rejects(renderArchive([a, b, photo(3)], progress), /PNG/);
  assert.deepEqual(events, [a.file, 1, b.file]);
});
