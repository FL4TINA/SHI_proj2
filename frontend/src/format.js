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

// 판정 이유 (백엔드 pipeline.REASONS의 코드). long: 추천 카드, short: 대시보드 표
// 예전 기록이나 모르는 코드면 reasonLabel이 null을 돌려준다 → 화면에 표시하지 않는다
export const REASON_LABELS = {
  accepted: { short: '같은 질문', long: '저장된 캐시와 같은 질문으로 판단했습니다.' },
  below_threshold: { short: '확률 미달', long: '비슷한 캐시가 있지만 적중 확률이 기준값보다 낮습니다.' },
  ambiguous_intent: { short: '의도 애매', long: '뜻이 다른 캐시와 점수 차이가 작아 판단을 보류했습니다.' },
  too_short: { short: '너무 짧음', long: '문의가 너무 짧아 캐시로 판단하지 않았습니다.' },
  no_template: { short: '답장 틀 없음', long: '맞는 캐시에 쓸 수 있는 답장 틀이 없습니다.' },
  context_filter: { short: '문맥 필터', long: '짧거나 앞 대화에 기대는 메시지라 캐시를 건너뛰었습니다.' },
  weekday_conflict: { short: '요일 불일치', long: '문의의 요일과 캐시 답장의 날짜 표현이 맞지 않습니다.' },
  unknown_category: { short: '업종 없음', long: '이 업종은 저장된 캐시가 없습니다.' },
  no_cache: { short: '캐시 끔', long: '캐시 판정을 쓰지 않는 설정입니다.' },
  regenerated: { short: '다시 생성', long: '사장님이 다른 AI 답장을 요청했습니다.' },
  llm_budget_exceeded: { short: 'AI 한도', long: '오늘 AI 답장 비용 한도에 도달해 기본 안내 문구를 드립니다.' },
  no_shipping: { short: '배송 제외', long: '택배 배송이 없는 가게라 배송 이야기의 캐시 답장을 빼고 AI 답장을 만들었습니다.' },
  unfilled_slots: { short: '빈칸 못 채움', long: '캐시 답장의 메뉴·가격 빈칸을 채울 수 없어 AI 답장을 만들었습니다.' },
}

export function reasonLabel(reason, kind = 'long') {
  return REASON_LABELS[reason]?.[kind] ?? null
}

// 문의 구분 (백엔드 inquiry.TYPES). 고객 목록의 태그·필터
export const INQUIRY_LABELS = {
  delivery: '배송',
  refund: '환불',
  purchase: '구매',
  question: '문의',
}

// 사장님이 누른 버튼 (백엔드 feedback action). auto는 버튼이 아니라 자동 답장으로 보낸 기록
export const FEEDBACK_LABELS = {
  template_1: '캐시 답장 1 사용',
  template_2: '캐시 답장 2 사용',
  llm: 'AI 답장 사용',
  edited: '수정 후 사용',
  reject: '거절',
  auto: '자동 답장',
}
