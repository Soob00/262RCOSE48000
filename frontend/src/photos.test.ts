import assert from "node:assert/strict";
import { test, type TestContext } from "node:test";
import { DEFAULT_META, type DetectBox, type DetectResponse } from "./api.ts";
import { manualBox } from "./boxes.ts";
import { completeScan, editBoxes, newPhoto, nextScan, scanPhoto, undoEdit, validateFiles, type Photo } from "./photos.ts";

const file = (data: string, type = "image/png") => new File([data], "same.png", { type });
const photo = (id: number, status: Photo["status"]): Photo => ({
  ...newPhoto(id, file(String(id)), "A", "#000000", true), status,
});

test("여러 장 중 형식과 개별 용량이 맞는 파일은 이름이 같아도 순서대로 남긴다", () => {
  const a = file("a"), b = file("bb");
  const config = { ...DEFAULT_META, limits: { ...DEFAULT_META.limits, max_upload_bytes: 2 } };
  const { valid, warning } = validateFiles([a, file("x", "text/plain"), file("123"), b], config);
  assert.equal(valid.length, 2);
  assert.equal(valid[0], a);
  assert.equal(valid[1], b);
  assert.match(warning ?? "", /2개/);
  assert.equal(validateFiles([a, b], config).warning, null);
});

test("드래그 한 번은 한 단계로 되돌리고 다른 사진의 편집 기록과 섞이지 않는다", () => {
  const a = editBoxes(photo(1, "ready"), () => [manualBox("m0", [1, 2, 10, 10])], true);
  const b = editBoxes(photo(2, "ready"), () => [manualBox("m0", [8, 9, 20, 20])], true);
  const moved = editBoxes(a, () => [manualBox("m0", [3, 4, 10, 10])], false);
  const undone = undoEdit(moved, false);
  assert.deepEqual(undone.boxes, []);
  assert.deepEqual(undoEdit(undone, true).boxes, moved.boxes);
  assert.deepEqual(editBoxes(undone, () => [], true).future, []);
  assert.deepEqual(b.boxes[0].box, [8, 9, 20, 20]);
  assert.deepEqual(b.future, []);
  assert.equal(undone.labelsDirty, false);
  assert.equal(editBoxes(a, (boxes) => boxes, true, true).labelsDirty, true);
});

test("재시도보다 진행 중인 검사를 우선하고 실패한 사진은 늦은 응답으로 복구하지 않는다", () => {
  const retry = photo(1, "waiting"), running = photo(2, "scanning"), next = photo(3, "waiting");
  assert.equal(nextScan([retry, running, next]), running);
  const failed: Photo = { ...running, status: "failed", error: "검사 취소" };
  const result = { size: [30, 20] as [number, number], boxes: [], review: [], latency: null };
  assert.equal(completeScan(failed, result), failed);
  assert.equal(nextScan([failed, next]), next);
  const done = completeScan(running, result);
  assert.equal(done.status, "ready");
  assert.equal(nextScan([failed, done]), undefined);
});

const box = (type: string, masked: boolean): DetectBox => ({
  id: type, span_id: type, type, confidence: 1, box: [1, 2, 10, 10], source: "rule", masked_by_default: masked,
});
const response: DetectResponse = {
  model_version: "fixture", latency_ms: { ocr: 1, detect: 2, total: 3 }, image_size: [30, 20],
  boxes: [box("password", false), box("token", true), box("new_type", false)],
  review: [{ box: [0, 15, 10, 5], reason: "low_ocr_confidence" }],
};

// Node에는 createImageBitmap이 없다. 실제 네트워크를 쓰지 않고 디코더와 API 경계를 검증한다.
function mockScan(t: TestContext, request: () => Promise<Response>) {
  const close = t.mock.fn();
  Object.assign(globalThis, { createImageBitmap: async () => ({ width: 30, height: 20, close }) });
  t.after(() => { Reflect.deleteProperty(globalThis, "createImageBitmap"); });
  const fetch = t.mock.method(globalThis, "fetch", request);
  const ctrl = new AbortController();
  const scan = (blind = false, limit = 600) =>
    scanPhoto(file("a"), limit, "balanced", ["token", "new_type"], blind, ctrl.signal);
  return { scan, ctrl, fetch, close };
}

test("서버의 초기 가림과 제외 설정을 적용하되 미등록 유형은 가리고 검수 영역은 분리한다", async (t) => {
  const { scan } = mockScan(t, async () => Response.json(response));
  const result = await scan();
  assert.deepEqual(result.boxes.map((b) => b.masked), [false, false, true]);
  assert.deepEqual(result.boxes.map((b) => b.maskedByDefault), [false, true, true]);
  assert.deepEqual(result.review, [[0, 15, 10, 5]]);
});

test("blind 모드와 픽셀 상한 초과는 서버로 보내지 않고 비트맵을 해제한다", async (t) => {
  const { scan, fetch, close } = mockScan(t, async () => Response.json(response));
  assert.deepEqual(await scan(true), { size: [30, 20], boxes: [], review: [], latency: null });
  await assert.rejects(scan(false, 599), /해상도/);
  assert.equal(fetch.mock.callCount(), 0);
  assert.equal(close.mock.callCount(), 2);
});

test("서버 좌표계가 디코딩한 사진과 다르면 검사 결과를 거부한다", async (t) => {
  const { scan } = mockScan(t, async () => Response.json({ ...response, image_size: [20, 30] }));
  await assert.rejects(scan(), /크기가 다릅니다/);
});

test("요청을 취소한 뒤 성공 응답이 도착해도 적용하지 않는다", async (t) => {
  const { scan, ctrl } = mockScan(t, async () => {
    ctrl.abort();
    return Response.json(response);
  });
  await assert.rejects(scan(), { name: "AbortError" });
});
