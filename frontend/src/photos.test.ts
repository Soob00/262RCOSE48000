import assert from "node:assert/strict";
import { test, type TestContext } from "node:test";
import { DEFAULT_META, type DetectBox, type DetectResponse } from "./api.ts";
import { manualBox } from "./boxes.ts";
import { completeScan, editBoxes, markSaved, needsReviewBox, newPhoto, nextScan, saveLabel, scanPhoto, undoEdit, validateFiles, type Photo } from "./photos.ts";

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

test("PNG 저장한 사진만 표시하고 편집·색·라벨 변경과 실행 취소를 구분한다", () => {
  const a = photo(1, "ready"), b = photo(2, "ready");
  const [saved, untouched] = markSaved([a, b], [a]);
  assert.equal(saveLabel(saved), "저장 완료");
  assert.equal(untouched, b);
  assert.equal(saveLabel(untouched), "");
  const edited = editBoxes(saved, () => [manualBox("b", [0, 0, 50, 10])], true);
  assert.equal(saveLabel(edited), "저장 후 수정");
  assert.equal(saveLabel(undoEdit(edited, false)), "저장 완료");
  assert.equal(saveLabel({ ...saved, color: "#ffffff" }), "저장 후 수정");
  assert.equal(saveLabel({ ...saved, labels: false }), "저장 후 수정");
  assert.equal(saveLabel({ ...saved, status: "failed" }), "");
});

test("ZIP 생성 중 편집, 삭제, 추가한 사진에 잘못된 저장 표시가 생기지 않는다", () => {
  const a = photo(1, "ready"), b = photo(2, "ready"), c = photo(3, "ready");
  const current = [c, { ...a, labels: false }, photo(4, "ready")];
  const result = markSaved(current, [a, b, c]);
  assert.deepEqual(result.map((p) => p.id), [3, 1, 4]);
  assert.deepEqual(result.map(saveLabel), ["저장 완료", "저장 후 수정", ""]);
  assert.deepEqual(markSaved(result, result).map(saveLabel), Array(3).fill("저장 완료"));
});

test("낮은 신뢰도 또는 검토 사유가 있으면 사진과 탐지 목록에 확인 필요로 표시한다", () => {
  const box = manualBox("b", [1, 2, 10, 10]);
  assert.equal(needsReviewBox(box), false);
  assert.equal(needsReviewBox({ ...box, confidence: 0.7 }), false);
  assert.equal(needsReviewBox({ ...box, confidence: 0.69 }), true);
  assert.equal(needsReviewBox({ ...box, reason: "needs_review" }), true);
});
