import type { Rect } from './lib/coords'

export const PRESETS = ['strict', 'balanced', 'relaxed'] as const
export type Preset = (typeof PRESETS)[number]

export const MODES = ['rules', 'rules+entropy', 'rules+ai', 'full'] as const
export type Mode = (typeof MODES)[number]

/** 백엔드 응답의 박스 한 개 (검증 후) */
export interface ApiBox {
  type: string
  confidence: number
  /** [x, y, w, h] — 원본 이미지 픽셀 */
  box: [number, number, number, number]
  source: string
  masked_by_default: boolean
}

export interface LatencyMs {
  ocr: number | null
  detect: number | null
  total: number | null
}

export interface DetectResponse {
  boxes: ApiBox[]
  latency_ms: LatencyMs
  image_size: [number, number] | null
}

export type BoxGroup = 'secret' | 'pii' | 'aux' | 'manual' | 'unknown'

/** 검토 화면에서 다루는 박스. rect 는 항상 원본 이미지 픽셀 좌표. */
export interface ReviewBox {
  id: string
  type: string
  /** 수동 추가 박스는 null */
  confidence: number | null
  /** 'rule' | 'model' | 'both' | 'manual' (알 수 없는 값은 그대로 보존) */
  source: string
  rect: Rect
  masked: boolean
  maskedByDefault: boolean
}

export interface LoadedImage {
  bitmap: ImageBitmap
  width: number
  height: number
  /** API 전송 전용. 내보내기에는 절대 사용하지 않는다. */
  blob: Blob
  filename: string
}
