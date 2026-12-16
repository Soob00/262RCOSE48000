import assert from "node:assert/strict";
import { test } from "node:test";
import { manualBox, type Box } from "./boxes.ts";
import { drawMasks } from "./export.ts";

function draw(boxes: Box[], labels = true) {
  const calls: unknown[] = [];
  const ctx = {
    fillRect: (...args: number[]) => calls.push(args),
    fillText: (label: string) => calls.push(label),
    save() {}, beginPath() {}, rect() {}, clip() {}, restore() {},
  } as unknown as CanvasRenderingContext2D;
  drawMasks(ctx, boxes, "#000000", labels);
  return calls;
}

test("겹치는 개인 키와 다른 스팬도 전부 칠한 뒤 스팬별로 라벨을 한 번씩 그린다", () => {
  const line = { ...manualBox("line", [10, 10, 90, 18]), type: "private_key" };
  const region: Box = { ...line, id: "region", box: [10, 10, 140, 60] };
  const token = { ...manualBox("other", [10, 90, 80, 20]), type: "token" };
  const boxes = [line, region, token, { ...token, id: "off", masked: false }];
  const fills = [[7, 7, 96, 24], [7, 7, 146, 66], [7, 87, 86, 26]];
  assert.deepEqual(draw(boxes), [...fills, "[개인 키]", "[토큰]"]);
  assert.deepEqual(draw(boxes, false), fills);
});

test("첫 영역이 낮으면 같은 스팬의 다음 영역에 라벨을 그린다", () => {
  const first = manualBox("first", [10, 10, 120, 5]);
  const next = { ...manualBox("next", [10, 30, 80, 20]), spanId: first.spanId };
  assert.deepEqual(draw([first, next]), [[7, 7, 126, 11], [7, 27, 86, 26], "[수동 추가]"]);
});
