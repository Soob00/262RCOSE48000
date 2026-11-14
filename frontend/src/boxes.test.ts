import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { DetectBox } from './api.ts'
import { byPosition, fromCorners, fromResponse, manualBox, moveBy, replaceServerBoxes, setAll, toggleSpan } from './boxes.ts'
import { pixelRect } from './export.ts'

const raw = (over: Partial<DetectBox> = {}): DetectBox => ({
  id: '', span_id: '', type: 'token', confidence: 0.9, box: [0, 0, 10, 10], source: 'rule', masked_by_default: true,
  ...over,
})

test('id가 비어 있으면 프론트가 붙이고, 목록은 위→아래·왼쪽→오른쪽 순서다', () => {
  const boxes = fromResponse([raw({ box: [50, 20, 5, 5] }), raw({ box: [10, 20, 5, 5] }), raw({ box: [0, 5, 5, 5] })])
  assert.deepEqual(boxes.map((b) => b.spanId), ['b0', 'b1', 'b2'])
  assert.deepEqual([...boxes].sort(byPosition).map((b) => b.id), ['b2', 'b1', 'b0'])
})

test('같은 span_id의 박스는 같이 꺼지고, 다른 묶음은 그대로다', () => {
  const boxes = fromResponse([
    raw({ id: 'b0', span_id: 's0' }),
    raw({ id: 'b1', span_id: 's0', box: [0, 12, 10, 10] }),
    raw({ id: 'b2', span_id: 's1', box: [0, 30, 10, 10] }),
  ])
  assert.deepEqual(toggleSpan(boxes, 'b1').map((b) => b.masked), [false, false, true])
})

test('기본값으로: 서버 박스는 masked_by_default로, 수동 추가는 켜짐으로 돌아간다', () => {
  const boxes = [...fromResponse([raw(), raw({ type: 'hash_or_id', masked_by_default: false })]), manualBox('m0', [1, 1, 5, 5])]
  assert.deepEqual(setAll(boxes, 'off').map((b) => b.masked), [false, false, false])
  assert.deepEqual(setAll(setAll(boxes, 'off'), 'default').map((b) => b.masked), [true, false, true])
})

test('다시 탐지하면 서버 박스는 새 결과로 바뀌고 수동 추가 박스는 남는다', () => {
  const before = [...fromResponse([raw({ type: 'token' }), raw({ type: 'password' })]), manualBox('m0', [1, 1, 5, 5])]
  const after = replaceServerBoxes(before, fromResponse([raw({ type: 'api_key' })]))
  assert.deepEqual(after.map((b) => `${b.id}:${b.type}`), ['m0:manual', 'b0:api_key'])
})

test('내보낼 때 박스는 바깥쪽 정수 픽셀로 넓혀 칠한다 (가장자리 반투명 방지)', () => {
  assert.deepEqual(pixelRect([10.4, 20.6, 5.2, 3.1]), [10, 20, 6, 4]) // 10.4~15.6 → 10~16, 20.6~23.7 → 20~24
  assert.deepEqual(pixelRect([3, 4, 5, 6]), [3, 4, 5, 6])
})

test('이동은 이미지 밖으로 나가지 않고, 거꾸로 끈 드래그도 양수 크기가 된다', () => {
  assert.deepEqual(moveBy([90, 5, 20, 10], 50, -50, [100, 100]), [80, 0, 20, 10])
  assert.deepEqual(fromCorners(30, 40, 10, 15), [10, 15, 20, 25])
})

test('서버가 준 근거(reason)를 버리지 않는다: 확인 필요는 그대로, 공유 링크는 표시 타입을 바꾼다', () => {
  const [review, link, plain] = fromResponse([
    raw({ type: 'password', reason: 'needs_review' }),
    raw({ type: 'hash_or_id', masked_by_default: false, reason: 'share_link' }),
    raw(),
  ])
  assert.deepEqual([review.type, review.reason, review.masked], ['password', 'needs_review', true])
  assert.deepEqual([link.type, link.reason, link.masked], ['share_link', 'share_link', false])
  assert.equal(plain.reason, null)
  assert.equal(manualBox('m0', [1, 1, 5, 5]).reason, null)
})
