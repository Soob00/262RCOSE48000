import assert from 'node:assert/strict'
import { test } from 'node:test'
import { buildAnnotation, problems, type ScreenMeta } from './annotation.ts'
import { type Box, linkSpans, manualBox, unlinkBox } from './boxes.ts'

const box = (id: string, type: string, rect: Box['box'], text = ''): Box => ({
  id, spanId: id, type, confidence: 0.9, box: rect, source: 'rule', maskedByDefault: true, masked: true, reason: null, text,
})
const meta: ScreenMeta = { file: 'term_012.png', screenKind: 'terminal', conditions: ['wrapped', 'dark'], annotator: ' A ' }

test('여러 줄을 같은 스팬으로 묶으면 기존 묶음째 합쳐지고, 빼면 혼자가 된다', () => {
  const boxes = [box('b0', 'token', [0, 0, 9, 9]), box('b1', 'token', [0, 10, 9, 9]), box('b2', 'token', [0, 20, 9, 9])]
  const linked = linkSpans(linkSpans(boxes, ['b1', 'b2']), ['b0', 'b1'])
  assert.deepEqual(linked.map((b) => b.spanId), ['b0', 'b0', 'b0'])
  assert.deepEqual(unlinkBox(linked, 'b0', 'x0').map((b) => b.spanId), ['x0', 'b0', 'b0'])
})

test('정답 JSON: 위→아래 순서로 b0·s0를 새로 매기고, 묶음은 같은 span_id, 좌표는 0.1px로 반올림', () => {
  const boxes = linkSpans(
    [box('m7', 'token', [5, 40.04, 100, 10], 'tail'), box('b3', 'token', [5.123, 20, 300, 10], 'eyJhbGci'), box('b9', 'password', [0, 0, 50, 10], 'pw')],
    ['m7', 'b3'],
  )
  const a = buildAnnotation(boxes, meta, [1920, 1080])
  assert.equal(a.format, 'pixelclean-annotation')
  assert.deepEqual(a.image, { file: 'term_012.png', width: 1920, height: 1080 })
  assert.deepEqual(a.conditions, ['dark', 'wrapped']) // 고정된 순서
  assert.equal(a.annotator, 'A')
  assert.deepEqual(a.boxes, [
    { id: 'b0', span_id: 's0', type: 'password', box: [0, 0, 50, 10], text: 'pw' },
    { id: 'b1', span_id: 's1', type: 'token', box: [5.1, 20, 300, 10], text: 'eyJhbGci' },
    { id: 'b2', span_id: 's1', type: 'token', box: [5, 40, 100, 10], text: 'tail' },
  ])
})

test('내보내기 전 검사: 화면 정보·타입 없는 수동 박스·값 없는 가리는 박스를 막고, 보조 타입은 값이 없어도 된다', () => {
  const ok = [box('b0', 'token', [0, 0, 9, 9], 'x'), box('b1', 'hash_or_id', [0, 10, 9, 9])]
  assert.deepEqual(problems(ok, meta), [])
  const bad = [...ok, box('b2', 'password', [0, 20, 9, 9]), manualBox('m0', [0, 30, 9, 9])]
  assert.deepEqual(problems(bad, { file: '', screenKind: '', conditions: [], annotator: ' ' }), [
    '파일명', '화면 종류', '작성자', '타입을 고르지 않은 박스 1개', '값을 적지 않은 박스 1개',
  ])
})
