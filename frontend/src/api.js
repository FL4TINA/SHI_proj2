// 백엔드 API 호출을 한곳에 모은다.
// 주소는 /api로 시작하고, 개발 중에는 Vite 프록시(vite.config.js)가 백엔드(localhost:8000)로 넘겨준다.

const CONNECTION_ERROR = '서버에 연결할 수 없습니다. 백엔드가 켜져 있는지 확인해 주세요.'

async function request(path, { method = 'GET', body } = {}) {
  let response
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers: body ? { 'Content-Type': 'application/json' } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    })
  } catch {
    // 네트워크 자체가 실패한 경우 (프론트 개발 서버도 꺼져 있는 등)
    throw new Error(CONNECTION_ERROR)
  }

  // 응답 본문이 JSON이 아닐 수도 있어서(프록시 오류 등) 실패해도 멈추지 않게 한다
  const data = await response.json().catch(() => null)

  if (!response.ok) {
    // 백엔드가 꺼져 있으면 프록시가 본문 없이 5xx를 돌려준다
    if (!data && response.status >= 500) throw new Error(CONNECTION_ERROR)
    // FastAPI는 {"detail": "..."} 형태로 에러를 준다. 입력 검증 실패(422)는 detail이 배열이다.
    const detail = typeof data?.detail === 'string' ? data.detail : `요청을 처리하지 못했습니다 (${response.status})`
    throw new Error(detail)
  }
  return data
}

// POST /api/conversations → { conversation_id, customer_name } (이름은 "고객 {id}"로 자동)
export function createConversation(category) {
  return request('/conversations', { method: 'POST', body: { category } })
}

// GET /api/conversations → 고객 목록 (최근에 메시지가 오간 고객부터). waiting: 답장 대기
export function listConversations() {
  return request('/conversations')
}

// GET /api/conversations/{id} → { messages, pending } (pending: 아직 처리하지 않은 답장 추천 또는 null)
export function getConversation(conversationId) {
  return request(`/conversations/${conversationId}`)
}

// PATCH /api/conversations/{id} → 그 고객의 자동 답장 켜기·끄기
export function setAutoReply(conversationId, autoReply) {
  return request(`/conversations/${conversationId}`, { method: 'PATCH', body: { auto_reply: autoReply } })
}

// POST /api/conversations/{id}/owner-messages → 사장님 직접 메시지 (자동 답장이 켜져 있어도 언제든). 저장된 메시지를 돌려준다
export function sendOwnerMessage(conversationId, text) {
  return request(`/conversations/${conversationId}/owner-messages`, { method: 'POST', body: { text } })
}

// 사장님 화면 실시간 연결 주소 (SSE). 이벤트: message, typing, decision, conversation
export const OWNER_EVENTS_URL = '/api/events'

// POST /api/conversations/{id}/messages → 답장 초안과 판정 정보 (자동 답장이 켜져 있으면 auto_reply에 보낸 답장)
export function sendMessage(conversationId, { text, category, threshold }) {
  return request(`/conversations/${conversationId}/messages`, {
    method: 'POST',
    body: { text, category, threshold },
  })
}

// POST /api/decisions/{id}/feedback → 사장님이 어떤 버튼을 눌렀는지 기록
// action: template_1 | template_2 (캐시 답장) | llm (AI 답장) | edited (수정 후 사용) | reject (거절)
export function sendFeedback(decisionId, { action, finalText }) {
  return request(`/decisions/${decisionId}/feedback`, {
    method: 'POST',
    body: { action, final_text: finalText },
  })
}

// POST /api/decisions/{id}/regenerate → 같은 고객 메시지로 AI 답장을 다시 만든다 (새 decision_id)
export function regenerate(decisionId) {
  return request(`/decisions/${decisionId}/regenerate`, { method: 'POST' })
}

// GET /api/model → { verifier, model_version, default_threshold, llm_provider, llm_model }
export function getModel() {
  return request('/model')
}

// GET /api/simulation → { source, default_threshold, rows: [{threshold, hit_rate, accuracy, correct_per_100, wrong_per_100, llm_per_100}] }
// source가 "mock"이면 임시 곡선이다 (TODO(ML팀 연결): 백엔드가 실제 곡선 CSV를 읽게 바뀌면 source가 바뀐다)
export function getSimulation() {
  return request('/simulation')
}

// GET /api/examples?category= → [{ category, text, expected }] (지금 업종의 예시 문의)
export function getExamples(category) {
  return request(`/examples?category=${encodeURIComponent(category)}`)
}

// GET /api/stats → 메시지·캐시 적중·LLM 호출 수, 실제 비용 등
export function getStats() {
  return request('/stats')
}

// GET /api/decisions → 최근 판정 목록 (최신순)
export function getDecisions(limit = 20) {
  return request(`/decisions?limit=${limit}`)
}

// GET /api/logs → 처리 이력 로그 (최신순). type을 주면 그 종류만
export function getLogs({ limit = 100, type } = {}) {
  const params = new URLSearchParams({ limit: String(limit) })
  if (type) params.set('type', type)
  return request(`/logs?${params}`)
}
