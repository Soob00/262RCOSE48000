import { describe, expect, it } from 'vitest'
import {
  backingStoreSize,
  clampRect,
  clientToImage,
  cssToImage,
  fitView,
  handlePoint,
  hitTestHandle,
  hitTestRects,
  imageToCss,
  moveRectWithin,
  normalizeRect,
  oppositeHandle,
  rectImageToCss,
  resizeRect,
  scaleRect,
  toExportRect,
} from './coords'

const IMAGE = { width: 2000, height: 1000 }

describe('fitView', () => {
  it('컨테이너에 맞게 비율을 유지하며 축소한다', () => {
    const v = fitView(IMAGE, { width: 1000, height: 800 })
    expect(v.scale).toBeCloseTo(0.5)
    expect(v.cssWidth).toBeCloseTo(1000)
    expect(v.cssHeight).toBeCloseTo(500)
  })

  it('높이가 제약일 때는 높이에 맞춘다', () => {
    const v = fitView(IMAGE, { width: 5000, height: 250 })
    expect(v.scale).toBeCloseTo(0.25)
    expect(v.cssWidth).toBeCloseTo(500)
  })

  it('기본적으로 확대하지 않는다', () => {
    const v = fitView({ width: 100, height: 50 }, { width: 1000, height: 1000 })
    expect(v.scale).toBe(1)
    expect(v.cssWidth).toBe(100)
  })

  it('컨테이너가 0 이어도 NaN/0 스케일이 되지 않는다', () => {
    const v = fitView(IMAGE, { width: 0, height: 0 })
    expect(v.scale).toBeGreaterThan(0)
    expect(Number.isFinite(v.cssWidth)).toBe(true)
  })
})

describe('backingStoreSize', () => {
  it('DPR 을 곱해 정수로 반올림한다', () => {
    expect(backingStoreSize({ width: 1000, height: 500 }, 2)).toEqual({ width: 2000, height: 1000 })
    expect(backingStoreSize({ width: 333.3, height: 100.2 }, 1.5)).toEqual({ width: 500, height: 150 })
  })

  it('잘못된 DPR 은 1 로 취급하고 최소 1px 을 보장한다', () => {
    expect(backingStoreSize({ width: 10, height: 10 }, 0)).toEqual({ width: 10, height: 10 })
    expect(backingStoreSize({ width: 0, height: 0 }, 2)).toEqual({ width: 1, height: 1 })
  })
})

describe('image <-> css 변환', () => {
  const view = fitView(IMAGE, { width: 800, height: 800 }) // scale 0.4

  it('왕복 변환이 원래 값을 돌려준다', () => {
    const p = { x: 1234.5, y: 678.25 }
    const back = cssToImage(imageToCss(p, view), view)
    expect(back.x).toBeCloseTo(p.x)
    expect(back.y).toBeCloseTo(p.y)
  })

  it('사각형도 같은 비율로 변환한다', () => {
    const r = rectImageToCss({ x: 100, y: 200, w: 300, h: 50 }, view)
    expect(r.x).toBeCloseTo(40)
    expect(r.y).toBeCloseTo(80)
    expect(r.w).toBeCloseTo(120)
    expect(r.h).toBeCloseTo(20)
  })
})

describe('clientToImage', () => {
  it('캔버스 위치와 표시 크기를 반영해 원본 픽셀로 변환한다', () => {
    const bounds = { left: 100, top: 50, width: 1000, height: 500 }
    expect(clientToImage({ x: 100, y: 50 }, bounds, IMAGE)).toEqual({ x: 0, y: 0 })
    expect(clientToImage({ x: 600, y: 300 }, bounds, IMAGE)).toEqual({ x: 1000, y: 500 })
    expect(clientToImage({ x: 1100, y: 550 }, bounds, IMAGE)).toEqual({ x: 2000, y: 1000 })
  })

  it('결과는 devicePixelRatio 와 무관하다 (bounds 는 CSS px)', () => {
    const bounds = { left: 0, top: 0, width: 500, height: 250 }
    const p = clientToImage({ x: 125, y: 125 }, bounds, IMAGE)
    expect(p).toEqual({ x: 500, y: 500 })
  })

  it('bounds 가 0 이면 안전한 값을 돌려준다', () => {
    expect(clientToImage({ x: 5, y: 5 }, { left: 0, top: 0, width: 0, height: 0 }, IMAGE)).toEqual({ x: 0, y: 0 })
  })
})

describe('사각형 유틸', () => {
  it('normalizeRect 는 어느 방향으로 끌어도 양수 크기를 만든다', () => {
    expect(normalizeRect({ x: 50, y: 80 }, { x: 10, y: 20 })).toEqual({ x: 10, y: 20, w: 40, h: 60 })
  })

  it('clampRect 는 이미지와의 교집합을 구한다', () => {
    expect(clampRect({ x: -10, y: -10, w: 50, h: 50 }, IMAGE)).toEqual({ x: 0, y: 0, w: 40, h: 40 })
    expect(clampRect({ x: 1990, y: 990, w: 50, h: 50 }, IMAGE)).toEqual({ x: 1990, y: 990, w: 10, h: 10 })
    expect(clampRect({ x: 3000, y: 0, w: 10, h: 10 }, IMAGE).w).toBe(0)
  })

  it('moveRectWithin 은 크기를 유지하며 경계 안에 머문다', () => {
    const r = { x: 10, y: 10, w: 100, h: 100 }
    expect(moveRectWithin(r, -50, 5, IMAGE)).toEqual({ x: 0, y: 15, w: 100, h: 100 })
    expect(moveRectWithin(r, 5000, 5000, IMAGE)).toEqual({ x: 1900, y: 900, w: 100, h: 100 })
  })

  it('scaleRect 는 축별 비율을 적용한다', () => {
    expect(scaleRect({ x: 10, y: 10, w: 20, h: 20 }, 2, 0.5)).toEqual({ x: 20, y: 5, w: 40, h: 10 })
  })
})

describe('히트 테스트', () => {
  const big = { x: 0, y: 0, w: 500, h: 500 }
  const small = { x: 100, y: 100, w: 50, h: 50 }

  it('겹치면 가장 작은 박스를 고른다', () => {
    expect(hitTestRects({ x: 120, y: 120 }, [big, small])).toBe(1)
    expect(hitTestRects({ x: 300, y: 300 }, [big, small])).toBe(0)
    expect(hitTestRects({ x: 900, y: 900 }, [big, small])).toBe(-1)
  })

  it('pad 만큼 바깥도 허용한다', () => {
    expect(hitTestRects({ x: 152, y: 120 }, [small])).toBe(-1)
    expect(hitTestRects({ x: 152, y: 120 }, [small], 3)).toBe(0)
  })

  it('허용 반경 안의 가장 가까운 핸들을 찾는다', () => {
    expect(hitTestHandle({ x: 101, y: 99 }, small, 5)).toBe('nw')
    expect(hitTestHandle({ x: 149, y: 152 }, small, 5)).toBe('se')
    expect(hitTestHandle({ x: 125, y: 125 }, small, 5)).toBeNull()
  })

  it('handlePoint / oppositeHandle', () => {
    expect(handlePoint(small, 'ne')).toEqual({ x: 150, y: 100 })
    expect(handlePoint(small, oppositeHandle('ne'))).toEqual({ x: 100, y: 150 })
  })
})

describe('resizeRect', () => {
  it('anchor 를 고정하고 끌린 꼭짓점을 따라간다', () => {
    expect(resizeRect({ x: 100, y: 100 }, { x: 300, y: 250 }, IMAGE)).toEqual({ x: 100, y: 100, w: 200, h: 150 })
  })

  it('반대편으로 넘어가도(뒤집힘) 정상 동작한다', () => {
    expect(resizeRect({ x: 100, y: 100 }, { x: 40, y: 60 }, IMAGE)).toEqual({ x: 40, y: 60, w: 60, h: 40 })
  })

  it('이미지 밖으로 나가지 않는다', () => {
    expect(resizeRect({ x: 100, y: 100 }, { x: 9999, y: -50 }, IMAGE)).toEqual({ x: 100, y: 0, w: 1900, h: 100 })
  })

  it('최소 크기를 보장하되 anchor 쪽 변은 유지한다', () => {
    expect(resizeRect({ x: 100, y: 100 }, { x: 101, y: 101 }, IMAGE, 4)).toEqual({ x: 100, y: 100, w: 4, h: 4 })
    expect(resizeRect({ x: 100, y: 100 }, { x: 99, y: 99 }, IMAGE, 4)).toEqual({ x: 96, y: 96, w: 4, h: 4 })
  })
})

describe('toExportRect', () => {
  it('항상 바깥쪽으로 반올림해 원래 영역을 완전히 덮는다', () => {
    expect(toExportRect({ x: 10.4, y: 20.6, w: 30.2, h: 9.9 }, IMAGE)).toEqual({ x: 10, y: 20, w: 31, h: 11 })
  })

  it('이미지 경계로 자른다', () => {
    expect(toExportRect({ x: -5.5, y: 995.2, w: 20, h: 20 }, IMAGE)).toEqual({ x: 0, y: 995, w: 15, h: 5 })
  })

  it('빈 영역이면 null', () => {
    expect(toExportRect({ x: 2500, y: 0, w: 10, h: 10 }, IMAGE)).toBeNull()
    expect(toExportRect({ x: 10, y: 10, w: 0, h: 10 }, IMAGE)).toBeNull()
  })
})
