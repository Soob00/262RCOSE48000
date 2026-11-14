// 백엔드 계약: docs/contracts.md 2절. 개발 서버가 /api → localhost:8000 으로 넘긴다.
export type Source = 'rule' | 'model' | 'both'
export type Preset = 'strict' | 'balanced' | 'relaxed'
export type Reason = 'needs_review' | 'share_link'

// 민감도 프리셋(FRONTEND_REQUEST 3-2절). 임계값은 백엔드 presets.yaml에만 있고 프론트는 이름만 보낸다.
// GET /meta가 생기면 목록과 기본값을 거기서 받는다
export const PRESETS: { id: Preset; label: string; hint: string }[] = [
  { id: 'strict', label: '엄격', hint: '의심스러우면 다 가린다' },
  { id: 'balanced', label: '균형 (기본)', hint: '보통' },
  { id: 'relaxed', label: '완화', hint: '확실한 것만 가린다' },
]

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
