import assert from "node:assert/strict";
import { test } from "node:test";
import { nextZoom, zoomLabel } from "./zoom.ts";

test("화면에 맞춘 3200px 사진은 800px에서 축소하면 640px이 된다", () => {
  const fit = 800 / 3200;
  assert.equal(zoomLabel(fit), "25%");
  assert.equal(nextZoom(fit, -1) * 3200, 640);
  assert.equal(nextZoom(fit, 1), 0.5);
  assert.equal(nextZoom(0.137, -1), 0.125);
  assert.equal(zoomLabel(0.125), "12.5%");
});

test("아주 작은 화면부터 최대 확대까지 버튼의 반대 방향으로 배율이 바뀌지 않는다", () => {
  for (const scale of [0.002, 0.01, 0.03, 0.075, 0.1, 0.24, 0.51, 1, 1.5, 3]) {
    const lower = nextZoom(scale, -1);
    const higher = nextZoom(scale, 1);
    assert.ok(scale > 0.01 ? lower < scale : lower === scale);
    assert.ok(scale < 3 ? higher > scale : higher === scale);
  }
});
