import { describe, expect, it } from 'vitest'
import { ApiError, parseDetectResponse } from './api'
import { toReviewBoxes } from './boxes'

// 주의: 테스트 값은 모두 명백한 가짜 값이다. (실제 키·개인정보 없음)
const SAMPLE = {
  boxes: [
    { type: 'email', confidence: 0.8, box: [300, 200, 120, 18], source: 'model', masked_by_default: true },
    { type: 'api_key', confidence: 0.97, box: [10, 20, 200, 18], source: 'rule', masked_by_default: true },
    { type: 'placeholder', confidence: 0.6, box: [10, 60, 80, 18], source: 'both', masked_by_default: false },
  ],
  latency_ms: { ocr: 120, detect: 35.5, total: 160 },
  image_size: [800, 600],
}

describe('parseDetectResponse', () => {
  it('정상 응답을 해석한다', () => {
    const r = parseDetectResponse(SAMPLE)
    expect(r.boxes).toHaveLength(3)
    expect(r.latency_ms).toEqual({ ocr: 120, detect: 35.5, total: 160 })
    expect(r.image_size).toEqual([800, 600])
  })

  it('형식이 잘못된 박스는 건너뛰고, 필드 누락 시 안전한 쪽(마스킹)으로 둔다', () => {
    const r = parseDetectResponse({
      boxes: [
        { type: 'token', confidence: 2, box: [1, 2, 3, 4] },
        { type: 'token', box: [1, 2, 3] },
        { type: 'token', box: [1, 2, 0, 4] },
        { type: 'token', box: ['a', 2, 3, 4] },
        null,
      ],
    })
    expect(r.boxes).toHaveLength(1)
    expect(r.boxes[0].confidence).toBe(1)
    expect(r.boxes[0].masked_by_default).toBe(true)
    expect(r.latency_ms).toEqual({ ocr: null, detect: null, total: null })
    expect(r.image_size).toBeNull()
  })

  it('boxes 가 없으면 ApiError 를 던진다', () => {
    expect(() => parseDetectResponse({ detail: 'x' })).toThrow(ApiError)
    expect(() => parseDetectResponse(null)).toThrow(ApiError)
  })
})

describe('toReviewBoxes', () => {
  it('masked_by_default 를 초기 상태로 쓰고 읽기 순서로 정렬한다', () => {
    const r = parseDetectResponse(SAMPLE)
    const boxes = toReviewBoxes(r.boxes, { width: 800, height: 600 }, r.image_size)
    expect(boxes.map((b) => b.type)).toEqual(['api_key', 'placeholder', 'email'])
    expect(boxes.map((b) => b.masked)).toEqual([true, false, true])
    expect(boxes[0].rect).toEqual({ x: 10, y: 20, w: 200, h: 18 })
    expect(new Set(boxes.map((b) => b.id)).size).toBe(3)
  })

  it('서버가 보고한 크기와 다르면 비율로 보정하고 이미지 경계로 자른다', () => {
    const r = parseDetectResponse(SAMPLE)
    const boxes = toReviewBoxes(r.boxes, { width: 400, height: 300 }, r.image_size)
    expect(boxes[0].rect).toEqual({ x: 5, y: 10, w: 100, h: 9 })
    const clipped = toReviewBoxes(
      [{ type: 'name', confidence: 0.5, box: [390, 290, 50, 50], source: 'model', masked_by_default: true }],
      { width: 400, height: 300 },
      null,
    )
    expect(clipped[0].rect).toEqual({ x: 390, y: 290, w: 10, h: 10 })
  })
})
