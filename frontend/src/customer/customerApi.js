// 고객 화면(/chat)의 API 호출. 사장님 화면의 api.js와 나눠 둔다 (주소가 /api/public/…, 대화 토큰을 붙인다).
// 로그인한 고객은 로그인 토큰도 붙인다 (X-Customer-Token, 2026-10-14)

const BASE = '/api/public'
const CONNECTION_ERROR = '연결이 원활하지 않습니다. 잠시 후 다시 시도해 주세요.'

// status를 함께 넘겨서, 토큰이 맞지 않거나(401) 대화가 없으면(404) 화면이 새 대화로 시작할 수 있게 한다
export class ChatApiError extends Error {
  constructor(message, status) {
    super(message)
    this.status = status
  }
}

async function request(path, { method = 'GET', body, token, customerToken } = {}) {
  const headers = {}
  if (body) headers['Content-Type'] = 'application/json'
  if (token) headers['X-Chat-Token'] = token
  if (customerToken) headers['X-Customer-Token'] = customerToken
  let response
  try {
    response = await fetch(`${BASE}${path}`, { method, headers, body: body ? JSON.stringify(body) : undefined })
  } catch {
    throw new ChatApiError(CONNECTION_ERROR, 0)
  }
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    const detail = typeof data?.detail === 'string' ? data.detail : CONNECTION_ERROR
    throw new ChatApiError(detail, response.status)
  }
  return data
}

// 가게 목록 [{category, name, business_hours}] (A식당, B가구 … 순)
export function getShops() {
  return request('/shops')
}

// 이메일·비밀번호 로그인 → {customer: {email, name}, token}. 틀리면 401
export function login(email, password) {
  return request('/login', { method: 'POST', body: { email, password } })
}

// 저장해 둔 로그인 토큰이 아직 맞는지 → {email, name}. 틀리면 401
export function getMe(customerToken) {
  return request('/me', { customerToken })
}

// 내 문의 기록 (최근 것부터) → [{conversation_id, token, shop, created_at, updated_at, last_message}]
export function getMyChats(customerToken) {
  return request('/me/conversations', { customerToken })
}

// 가게를 골라 대화 시작 → {conversation_id, token, shop}
// customerToken이 있으면 그 고객의 대화(내 문의 기록에 남음), 없으면 게스트
export function startChat(category, customerToken = null) {
  return request('/conversations', { method: 'POST', body: { category }, customerToken })
}

// 고객 메시지 보내기 → {message, reply} (reply는 자동 답장. 꺼져 있으면 null이고 사장님 답장은 실시간으로 온다)
export function sendChatMessage(chat, text) {
  return request(`/conversations/${chat.conversationId}/messages`, { method: 'POST', body: { text }, token: chat.token })
}

// after 번호보다 뒤의 메시지 (처음 열 때 0, 다시 연결됐을 때 마지막으로 받은 번호)
export function getChatMessages(chat, after = 0) {
  return request(`/conversations/${chat.conversationId}/messages?after=${after}`, { token: chat.token })
}

// 실시간 연결 주소. EventSource는 헤더를 붙일 수 없어서 토큰을 주소에 넣는다
export function chatStreamUrl(chat) {
  return `${BASE}/conversations/${chat.conversationId}/stream?token=${encodeURIComponent(chat.token)}`
}
