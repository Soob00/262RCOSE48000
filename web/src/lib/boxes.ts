import type { ApiBox, BoxGroup, Mode, Preset, ReviewBox } from '../types'
import { clampRect, scaleRect, type Rect, type Size } from './coords'

export const MANUAL_TYPE = 'manual'
export const MANUAL_SOURCE = 'manual'

const TYPE_INFO: Record<string, { label: string; group: BoxGroup }> = {
  api_key: { label: 'API 키', group: 'secret' },
  token: { label: '토큰', group: 'secret' },
  password: { label: '비밀번호', group: 'secret' },
  connection_string: { label: '연결 문자열', group: 'secret' },
  private_key: { label: '개인 키', group: 'secret' },
  phone: { label: '전화번호', group: 'pii' },
  email: { label: '이메일', group: 'pii' },
  name: { label: '이름', group: 'pii' },
  address: { label: '주소', group: 'pii' },
  rrn: { label: '주민등록번호', group: 'pii' },
  account: { label: '계좌번호', group: 'pii' },
  card: { label: '카드번호', group: 'pii' },
  employee_id: { label: '사번', group: 'pii' },
  placeholder: { label: '플레이스홀더', group: 'aux' },
  hash_or_id: { label: '해시/ID', group: 'aux' },
  [MANUAL_TYPE]: { label: '수동 추가', group: 'manual' },
}

export const GROUP_INFO: Record<BoxGroup, { label: string; color: string }> = {
  secret: { label: '시크릿', color: '#f87171' },
  pii: { label: '개인정보', color: '#60a5fa' },
  aux: { label: '보조(기본 미마스킹)', color: '#a1a1aa' },
  manual: { label: '수동 추가', color: '#34d399' },
  unknown: { label: '기타', color: '#c084fc' },
}

const SOURCE_LABEL: Record<string, string> = {
  rule: '규칙',
  model: '모델',
  both: '규칙+모델',
  [MANUAL_SOURCE]: '수동',
}

export const PRESET_LABEL: Record<Preset, string> = {
  strict: '엄격 (strict)',
  balanced: '균형 (balanced)',
  relaxed: '완화 (relaxed)',
}

export const MODE_LABEL: Record<Mode, string> = {
  rules: '규칙만 (rules)',
  'rules+entropy': '규칙+엔트로피 (rules+entropy)',
  'rules+ai': '규칙+AI (rules+ai)',
  full: '전체 (full)',
}

export interface MaskColor {
  id: string
  label: string
  /** 반드시 불투명한 #rrggbb */
  value: string
}

/** 마스크는 불투명 단색만 허용한다. (블러/모자이크/픽셀화는 복원 가능하므로 제공하지 않음) */
export const MASK_COLORS: readonly MaskColor[] = [
  { id: 'black', label: '검정', value: '#000000' },
  { id: 'white', label: '흰색', value: '#ffffff' },
  { id: 'red', label: '빨강', value: '#d92d20' },
  { id: 'blue', label: '파랑', value: '#1d4ed8' },
]

export function typeLabel(type: string): string {
  return TYPE_INFO[type]?.label ?? type
}

export function groupOf(type: string): BoxGroup {
  return TYPE_INFO[type]?.group ?? 'unknown'
}

export function groupColor(type: string): string {
  return GROUP_INFO[groupOf(type)].color
}

export function sourceLabel(source: string): string {
  return SOURCE_LABEL[source] ?? source
}

export function formatConfidence(confidence: number | null): string {
  if (confidence === null) return '—'
  return `${Math.round(confidence * 100)}%`
}

let nextId = 1
function newId(): string {
  return `box-${nextId++}`
}

export function createManualBox(rect: Rect): ReviewBox {
  return {
    id: newId(),
    type: MANUAL_TYPE,
    confidence: null,
    source: MANUAL_SOURCE,
    rect,
    masked: true,
    maskedByDefault: true,
  }
}

export function isManual(box: ReviewBox): boolean {
  return box.source === MANUAL_SOURCE
}

/**
 * API 박스를 검토용 박스로 변환한다.
 * 응답의 image_size 가 브라우저가 디코드한 크기와 다르면 비율로 보정한다.
 * 읽기 순서(위→아래, 왼→오)로 정렬한다.
 */
export function toReviewBoxes(apiBoxes: readonly ApiBox[], image: Size, reported: [number, number] | null): ReviewBox[] {
  const sx = reported && reported[0] > 0 ? image.width / reported[0] : 1
  const sy = reported && reported[1] > 0 ? image.height / reported[1] : 1
  const out: ReviewBox[] = []
  for (const b of apiBoxes) {
    const raw: Rect = { x: b.box[0], y: b.box[1], w: b.box[2], h: b.box[3] }
    const rect = clampRect(scaleRect(raw, sx, sy), image)
    if (rect.w <= 0 || rect.h <= 0) continue
    out.push({
      id: newId(),
      type: b.type,
      confidence: b.confidence,
      source: b.source,
      rect,
      masked: b.masked_by_default,
      maskedByDefault: b.masked_by_default,
    })
  }
  out.sort((a, b) => a.rect.y - b.rect.y || a.rect.x - b.rect.x)
  return out
}
