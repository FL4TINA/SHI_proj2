// 화면 여러 곳에서 쓰는 표시 형식

// 서버 시각(UTC)을 내 컴퓨터 시간대의 "16:13:42"로
export function formatTime(isoText) {
  const date = new Date(isoText)
  return [date.getHours(), date.getMinutes(), date.getSeconds()].map((n) => String(n).padStart(2, '0')).join(':')
}

// 고객 목록용: 오늘이면 "14:02", 아니면 "10/6"
export function formatListTime(isoText) {
  const date = new Date(isoText)
  const today = new Date()
  if (date.toDateString() === today.toDateString()) {
    return [date.getHours(), date.getMinutes()].map((n) => String(n).padStart(2, '0')).join(':')
  }
  return `${date.getMonth() + 1}/${date.getDate()}`
}

// 적중 확률(0~1)을 "82%"와 색 단계(0~9, 10% 단위)로. 색 단계는 화면에 보이는 % 기준이라 숫자와 색이 어긋나지 않는다.
// 예: 0.8176 → { percent: 82, band: 8 }, 1.0 → { percent: 100, band: 9 }
export function percentBand(value) {
  const percent = Math.round(value * 100)
  return { percent, band: Math.min(9, Math.floor(percent / 10)) }
}

export function formatScore(value) {
  return value === null || value === undefined ? '-' : value.toFixed(2)
}

export function formatWon(value, digits = 2) {
  return value === null || value === undefined ? '—' : `${value.toFixed(digits)}원`
}

// 사장님이 누른 버튼 (백엔드 feedback action)
export const FEEDBACK_LABELS = {
  template_1: '캐시 답장 1 사용',
  template_2: '캐시 답장 2 사용',
  llm: 'AI 답장 사용',
  edited: '수정 후 사용',
  reject: '거절',
}
