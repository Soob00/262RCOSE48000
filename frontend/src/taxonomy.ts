import type { ServerMeta } from './api.ts'

// 서버가 없거나 라벨링 전용으로 실행할 때 사용할 기본값.
export type Group = 'secret' | 'pii' | 'aux' | 'manual'

export interface TypeInfo {
  label: string
  group: Group
  color: string
}

const TYPES: Record<string, TypeInfo> = {
  api_key: { label: 'API 키', group: 'secret', color: '#f87171' },
  token: { label: '토큰', group: 'secret', color: '#fb923c' },
  password: { label: '비밀번호', group: 'secret', color: '#ef4444' },
  connection_string: { label: '접속 문자열', group: 'secret', color: '#f97316' },
  private_key: { label: '개인 키', group: 'secret', color: '#dc2626' },
  phone: { label: '전화번호', group: 'pii', color: '#60a5fa' },
  email: { label: '이메일', group: 'pii', color: '#38bdf8' },
  name: { label: '이름', group: 'pii', color: '#a78bfa' },
  address: { label: '주소', group: 'pii', color: '#c084fc' },
  rrn: { label: '주민등록번호', group: 'pii', color: '#3b82f6' },
  account: { label: '계좌번호', group: 'pii', color: '#2563eb' },
  card: { label: '카드번호', group: 'pii', color: '#1d4ed8' },
  employee_id: { label: '사번·식별번호', group: 'pii', color: '#818cf8' },
  placeholder: { label: '더미 값', group: 'aux', color: '#9ca3af' },
  hash_or_id: { label: '해시·ID', group: 'aux', color: '#6b7280' },
  share_link: { label: '공유 링크', group: 'aux', color: '#94a3b8' }, // 라벨 전용(택소노미 클래스 아님) — D4 정답, docs/REDTEAM_GUIDE.md
  manual: { label: '수동 추가', group: 'manual', color: '#16a34a' }, // 프론트 전용 — 사용자가 드래그로 추가한 박스
}

export const knownType = (type: string) => Object.hasOwn(TYPES, type)

// 시작할 때 한 번 받아 검수 목록, 라벨 선택과 내보내기에 같은 이름을 쓴다.
export function loadTaxonomy(taxonomy: ServerMeta['taxonomy']) {
  for (const { id, label_ko, group, color } of taxonomy) {
    if (!knownType(id)) continue
    TYPES[id] = { label: label_ko, group, color }
  }
  for (const { types } of LABEL_GROUPS)
    for (const item of types) item.label = TYPES[item.id].label
}

// 백엔드가 새 타입을 먼저 추가해도 화면이 깨지지 않게 영문 id 그대로 보여 준다
export const typeInfo = (type: string): TypeInfo => knownType(type) ? TYPES[type] : { label: type, group: 'aux', color: '#9ca3af' }

// 라벨링 모드의 타입 드롭다운: 그룹별 택소노미 타입 ('manual'은 정답 타입이 아니라서 뺀다)
export const LABEL_GROUPS: { label: string; types: { id: string; label: string }[] }[] = (
  [['secret', '시크릿'], ['pii', '개인정보'], ['aux', '보조 (가리지 않음)']] as const
).map(([group, label]) => ({
  label,
  types: Object.entries(TYPES).filter(([, t]) => t.group === group).map(([id, t]) => ({ id, label: t.label })),
}))
