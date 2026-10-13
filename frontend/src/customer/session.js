// 고객 화면이 브라우저에 저장하는 값 (localStorage). 새로고침해도 이어지게 한다.
// - 로그인 상태 tocr-session: {type: 'customer', token, customer: {email, name}} 또는 {type: 'guest'} (없으면 로그인 화면)
// - 지금 보는 대화 tocr-chat: {conversationId, token, shop}
// 저장소를 쓸 수 없는 브라우저(사생활 보호 모드 등)에서도 화면은 동작한다 (새로고침하면 처음부터).

const SESSION_KEY = 'tocr-session'
const CHAT_KEY = 'tocr-chat'

function read(key) {
  try {
    return JSON.parse(localStorage.getItem(key))
  } catch {
    return null
  }
}

function write(key, value) {
  try {
    if (value) localStorage.setItem(key, JSON.stringify(value))
    else localStorage.removeItem(key)
  } catch {
    // 저장하지 못해도 화면은 동작한다
  }
}

export const loadSession = () => read(SESSION_KEY)
export const saveSession = (session) => write(SESSION_KEY, session)
export const loadChat = () => read(CHAT_KEY)
export const saveChat = (chat) => write(CHAT_KEY, chat)

// 처음 열 때의 로그인 상태. 시연 링크 /chat?guest는 로그인 화면을 건너뛰고 게스트로 시작한다
// (전에 로그인해 둔 브라우저여도 게스트로 바꾸고, 그 사람의 대화는 닫는다).
// ?guest는 주소에서 지운다: 게스트가 나중에 로그인한 뒤 새로고침해도 다시 게스트가 되지 않게
export function initialSession() {
  const params = new URLSearchParams(window.location.search)
  if (!params.has('guest')) return loadSession()
  const saved = loadSession()
  if (saved?.type !== 'guest') {
    saveSession({ type: 'guest' })
    saveChat(null)
  }
  params.delete('guest')
  const query = params.toString()
  window.history.replaceState(null, '', window.location.pathname + (query ? `?${query}` : ''))
  return { type: 'guest' }
}
