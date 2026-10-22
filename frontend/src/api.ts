// 백엔드 계약: docs/contracts.md 2절. 개발 서버가 /api → localhost:8000 으로 넘긴다.
export type Source = 'rule' | 'model' | 'both'

export interface DetectBox {
  id: string
  span_id: string
  type: string
  confidence: number
  box: [number, number, number, number] // 원본 이미지 픽셀 x, y, w, h
  source: Source
  masked_by_default: boolean
}

export interface DetectResponse {
  model_version: string
  boxes: DetectBox[]
  latency_ms: { ocr: number; detect: number; total: number }
  image_size: [number, number]
}

export async function detect(image: Blob, signal?: AbortSignal): Promise<DetectResponse> {
  const form = new FormData()
  form.append('image', image)
  const res = await fetch('/api/detect', { method: 'POST', body: form, signal })
  if (res.status === 502) throw new Error('백엔드(localhost:8000)에 연결할 수 없습니다. 서버가 켜져 있는지 확인하세요.')
  if (!res.ok) {
    const body = await res.json().catch(() => null)
    // 413·400은 detail이 한글 문장이고, 422는 FastAPI 검증 오류 배열이다
    throw new Error(typeof body?.detail === 'string' ? body.detail : `서버 오류 (${res.status})`)
  }
  return res.json()
}
