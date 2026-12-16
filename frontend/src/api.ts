// 백엔드 계약: docs/contracts.md 2절. 개발 서버가 /api → localhost:8000 으로 넘긴다.
export type Source = 'rule' | 'model' | 'both'
export type Preset = 'strict' | 'balanced' | 'relaxed'
export type Reason = 'needs_review' | 'share_link'

export interface ServerMeta {
  types: string[]
  scope: 'mvp' | 'all'
  formats: string[]
  limits: { max_upload_bytes: number; max_pixels: number }
  presets: Preset[]
  default_preset: Preset
  taxonomy: { id: string; label_ko: string; color: string; group: 'secret' | 'pii' | 'aux' }[]
}

export const DEFAULT_META: ServerMeta = {
  scope: 'mvp',
  types: ['api_key', 'token', 'password', 'connection_string', 'private_key', 'placeholder', 'hash_or_id'],
  formats: ['image/png', 'image/jpeg', 'image/webp'],
  limits: { max_upload_bytes: 15 * 1024 * 1024, max_pixels: 40_000_000 },
  presets: ['relaxed', 'balanced', 'strict'],
  default_preset: 'balanced',
  taxonomy: [],
}

export async function serverMeta(): Promise<ServerMeta> {
  const res = await fetch('/api/meta', { signal: AbortSignal.timeout(3000) })
  if (!res.ok) throw new Error('설정 조회 실패')
  const meta: ServerMeta = await res.json()
  if (!meta.limits?.max_upload_bytes || !meta.limits.max_pixels || !meta.presets?.includes(meta.default_preset) ||
      !meta.formats?.length || !Array.isArray(meta.types) || !Array.isArray(meta.taxonomy)) {
    throw new Error('지원하지 않는 서버 설정')
  }
  return meta
}

export interface DetectBox {
  id: string
  span_id: string
  type: string
  confidence: number
  box: [number, number, number, number] // 원본 이미지 픽셀 x, y, w, h
  source: Source
  masked_by_default: boolean
  // 계약 1.2: needs_review = 가렸지만 확인 필요(D3), share_link = 문서 공유 링크(D4, 회색). 없으면 null
  reason?: Reason | null
}

export interface LatencyMs {
  ocr: number
  detect: number
  total: number // 서버가 잰 OCR + 탐지 (업로드·네트워크 제외)
}

export interface DetectResponse {
  model_version: string
  boxes: DetectBox[]
  latency_ms: LatencyMs
  image_size: [number, number]
  review?: { box: DetectBox['box']; reason: 'low_ocr_confidence' }[]
}

export async function detect(image: Blob, preset: Preset, signal?: AbortSignal): Promise<DetectResponse> {
  const form = new FormData()
  form.append('image', image)
  form.append('preset', preset)
  const res = await fetch('/api/detect', { method: 'POST', body: form, signal })
  if (res.status === 502) throw new Error('백엔드(localhost:8000)에 연결할 수 없습니다. 서버가 켜져 있는지 확인하세요.')
  if (!res.ok) {
    const body = await res.json().catch(() => null)
    // 413·400은 detail이 한글 문장이고, 422는 FastAPI 검증 오류 배열이다
    throw new Error(typeof body?.detail === 'string' ? body.detail : `서버 오류 (${res.status})`)
  }
  return res.json()
}
