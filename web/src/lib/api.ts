import type { ApiBox, DetectResponse, LatencyMs, Mode, Preset } from '../types'

const rawBase: string = import.meta.env.VITE_API_BASE ?? '/api'
export const API_BASE = rawBase.replace(/\/+$/, '')

export type ApiErrorKind = 'network' | 'http' | 'invalid'

export class ApiError extends Error {
  readonly kind: ApiErrorKind
  readonly status: number | null

  constructor(kind: ApiErrorKind, message: string, status: number | null = null) {
    super(message)
    this.name = 'ApiError'
    this.kind = kind
    this.status = status
  }
}

export interface DetectResult {
  response: DetectResponse
  /** 요청 시작부터 JSON 파싱 완료까지 브라우저에서 측정한 왕복 시간 */
  roundTripMs: number
}

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === 'object' && v !== null
}

function finiteOrNull(v: unknown): number | null {
  return typeof v === 'number' && Number.isFinite(v) ? v : null
}

function parseBox(v: unknown): ApiBox | null {
  if (!isRecord(v)) return null
  const box = v.box
  if (!Array.isArray(box) || box.length !== 4) return null
  const nums = box.map(finiteOrNull)
  if (nums.some((n) => n === null)) return null
  const [x, y, w, h] = nums as number[]
  if (w <= 0 || h <= 0) return null
  const conf = finiteOrNull(v.confidence)
  return {
    type: typeof v.type === 'string' && v.type ? v.type : 'unknown',
    confidence: conf === null ? 0 : Math.min(Math.max(conf, 0), 1),
    box: [x, y, w, h],
    source: typeof v.source === 'string' && v.source ? v.source : 'unknown',
    // 값이 없거나 이상하면 안전한 쪽(마스킹)으로 둔다.
    masked_by_default: v.masked_by_default !== false,
  }
}

function parseLatency(v: unknown): LatencyMs {
  if (!isRecord(v)) return { ocr: null, detect: null, total: null }
  return { ocr: finiteOrNull(v.ocr), detect: finiteOrNull(v.detect), total: finiteOrNull(v.total) }
}

export function parseDetectResponse(data: unknown): DetectResponse {
  if (!isRecord(data) || !Array.isArray(data.boxes)) {
    throw new ApiError('invalid', '서버 응답 형식이 올바르지 않습니다.')
  }
  const boxes: ApiBox[] = []
  for (const item of data.boxes) {
    const parsed = parseBox(item)
    if (parsed) boxes.push(parsed)
  }
  let imageSize: [number, number] | null = null
  if (Array.isArray(data.image_size) && data.image_size.length === 2) {
    const w = finiteOrNull(data.image_size[0])
    const h = finiteOrNull(data.image_size[1])
    if (w !== null && h !== null && w > 0 && h > 0) imageSize = [w, h]
  }
  return { boxes, latency_ms: parseLatency(data.latency_ms), image_size: imageSize }
}

function detailToText(detail: unknown): string | null {
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    // FastAPI 검증 오류: [{loc, msg, type}, ...]
    const msgs = detail
      .map((d) => (isRecord(d) && typeof d.msg === 'string' ? d.msg : null))
      .filter((m): m is string => m !== null)
    if (msgs.length > 0) return msgs.join('; ')
  }
  return null
}

const UNREACHABLE = '백엔드 서버에 연결할 수 없습니다. 탐지 서버(기본 127.0.0.1:8000)가 실행 중인지 확인해 주세요.'

export async function detect(
  image: Blob,
  filename: string,
  preset: Preset,
  mode: Mode,
  signal?: AbortSignal,
): Promise<DetectResult> {
  const form = new FormData()
  form.append('image', image, filename)
  form.append('preset', preset)
  form.append('mode', mode)

  const started = performance.now()
  let res: Response
  try {
    res = await fetch(`${API_BASE}/detect`, {
      method: 'POST',
      body: form,
      signal,
      credentials: 'same-origin',
      cache: 'no-store',
    })
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') throw err
    throw new ApiError('network', UNREACHABLE)
  }

  if (!res.ok) {
    let detail: string | null = null
    try {
      const body: unknown = await res.json()
      if (isRecord(body)) detail = detailToText(body.detail)
    } catch {
      // JSON 이 아닌 오류 본문 (예: 개발 서버 프록시가 백엔드에 연결하지 못한 경우)
    }
    if (detail) throw new ApiError('http', `${detail} (HTTP ${res.status})`, res.status)
    if (res.status >= 500) throw new ApiError('network', `${UNREACHABLE} (HTTP ${res.status})`, res.status)
    throw new ApiError('http', `요청이 실패했습니다. (HTTP ${res.status})`, res.status)
  }

  let data: unknown
  try {
    data = await res.json()
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') throw err
    throw new ApiError('invalid', '서버 응답을 해석할 수 없습니다.')
  }
  const response = parseDetectResponse(data)
  return { response, roundTripMs: performance.now() - started }
}
