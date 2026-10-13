import { useCallback, useEffect, useRef, useState } from 'react'
import './customer.css'
import { getShops, sendChatMessage, startChat } from './customerApi.js'
import ShopPicker, { ShopBadge } from './ShopPicker.jsx'
import { useChatStream } from './useChatStream.js'

// 고객 화면 (/chat). 판정·비용 같은 정보 없이 가게를 고르고 문의만 한다.
// 1) 시작 화면: 인사말 + 큰 입력창, 입력창 아래 "가게 선택", 고른 가게는 입력창 위에 작게
// 2) 첫 메시지를 보내면 대화 화면: 위에 가게 표시, 가운데 말풍선, 아래 입력창
// 대화 번호·토큰은 브라우저에 저장해서 새로고침해도 이어진다 ("새 문의"로 지운다)

const STORAGE_KEY = 'tocr-chat'

function loadSavedChat() {
  try {
    return JSON.parse(localStorage.getItem(STORAGE_KEY))
  } catch {
    return null // 저장소를 쓸 수 없는 브라우저(사생활 보호 모드 등)
  }
}

function saveChat(chat) {
  try {
    if (chat) localStorage.setItem(STORAGE_KEY, JSON.stringify(chat))
    else localStorage.removeItem(STORAGE_KEY)
  } catch {
    // 저장하지 못해도 화면은 동작한다 (새로고침하면 새 대화)
  }
}

// 입력창: Enter로 보내고 Shift+Enter로 줄을 바꾼다
function Composer({ value, onChange, onSend, sending, placeholder, large }) {
  function handleKeyDown(event) {
    // 한글 조합 중(isComposing)의 Enter는 글자 확정용이라 보내지 않는다
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault()
      onSend()
    }
  }
  return (
    <div className={`cx-composer ${large ? 'cx-composer--large' : ''}`}>
      <textarea
        className="cx-input"
        rows={large ? 3 : 1}
        value={value}
        placeholder={placeholder}
        onChange={(event) => onChange(event.target.value)}
        onKeyDown={handleKeyDown}
        maxLength={1000}
      />
      <button
        type="button"
        className="cx-send"
        onClick={onSend}
        disabled={sending || !value.trim()}
        aria-label="보내기"
      >
        ↑
      </button>
    </div>
  )
}

function CustomerApp() {
  const [shops, setShops] = useState([])
  const [shop, setShop] = useState(null) // 시작 화면에서 고른 가게
  const [chat, setChat] = useState(loadSavedChat) // {conversationId, token, shop} 또는 null
  const [draft, setDraft] = useState('')
  const [pendingText, setPendingText] = useState(null) // 보냈지만 아직 서버에서 돌아오지 않은 내 메시지
  const [sending, setSending] = useState(false)
  const [error, setError] = useState(null)
  const bottomRef = useRef(null)

  const resetChat = useCallback((message = null) => {
    saveChat(null)
    setChat(null)
    setError(message)
  }, [])
  const handleExpired = useCallback(() => resetChat('이전 대화가 끝나서 새로 시작합니다.'), [resetChat])
  const { messages, typing, addMessages } = useChatStream(chat, handleExpired)

  useEffect(() => {
    document.title = '고객 문의'
    getShops()
      .then(setShops)
      .catch((e) => setError(e.message))
  }, [])

  // 보낸 내 메시지가 서버에서(실시간으로) 돌아오기 전까지만 임시 말풍선을 보여준다
  const showPending = pendingText !== null && !messages.some((m) => m.role === 'customer' && m.text === pendingText)

  // 새 메시지·작성 중 표시가 생기면 맨 아래로
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [messages, typing, showPending])

  async function handleSend() {
    const text = draft.trim()
    if (!text || sending) return
    if (!chat && !shop) {
      setError('문의할 가게를 먼저 골라 주세요.')
      return
    }
    setSending(true)
    setError(null)
    setPendingText(text)
    setDraft('')
    try {
      let current = chat
      if (!current) {
        const started = await startChat(shop.category)
        current = { conversationId: started.conversation_id, token: started.token, shop: started.shop }
        saveChat(current)
        setChat(current) // 대화 화면으로 바뀌고 실시간 연결이 열린다
      }
      const result = await sendChatMessage(current, text)
      addMessages(current.conversationId, [result.message, ...(result.reply ? [result.reply] : [])])
    } catch (e) {
      if (e.status === 401 || e.status === 404) {
        resetChat('이전 대화가 끝나서 새로 시작합니다. 다시 보내 주세요.')
      } else {
        setError(e.message)
      }
      setDraft(text) // 보내지 못한 글은 입력창에 돌려준다
    } finally {
      setPendingText(null)
      setSending(false)
    }
  }

  // ---------- 시작 화면 ----------
  if (!chat) {
    return (
      <main className="cx-page cx-start">
        <div className="cx-start-box">
          <h1 className="cx-greeting">무엇을 도와드릴까요?</h1>
          <p className="cx-sub">가게를 고르고 궁금한 점을 남겨 주세요.</p>
          <div className="cx-start-form">
            {shop && <ShopBadge shop={shop} onClear={() => setShop(null)} />}
            <Composer
              large
              value={draft}
              onChange={setDraft}
              onSend={handleSend}
              sending={sending}
              placeholder={shop ? `${shop.name}에 문의할 내용을 입력하세요` : '문의 내용을 입력하세요'}
            />
            <ShopPicker
              shops={shops}
              value={shop}
              onChange={(next) => {
                setShop(next)
                setError(null)
              }}
            />
            {error && <p className="cx-error" role="alert">{error}</p>}
          </div>
        </div>
      </main>
    )
  }

  // ---------- 대화 화면 ----------
  const showTyping = typing || sending
  return (
    <main className="cx-page cx-chat">
      <header className="cx-chat-header">
        <ShopBadge shop={chat.shop} compact />
        <button
          type="button"
          className="cx-new"
          onClick={() => {
            setShop(chat.shop) // 같은 가게로 새 문의를 바로 시작할 수 있게
            resetChat()
          }}
        >
          새 문의
        </button>
      </header>

      <ol className="cx-messages" aria-live="polite">
        {messages.map((m) =>
          m.role === 'customer' ? (
            <li key={m.id} className="cx-row cx-row--me">
              <p className="cx-bubble cx-bubble--me">{m.text}</p>
            </li>
          ) : (
            // 자동 답장(bot)과 사장님 답장(owner) 모두 고객에게는 가게 답장이다
            <li key={m.id} className="cx-row">
              <span className="cx-sender">{chat.shop.name}</span>
              <p className="cx-bubble">{m.text}</p>
            </li>
          ),
        )}
        {showPending && (
          <li className="cx-row cx-row--me">
            <p className="cx-bubble cx-bubble--me cx-bubble--pending">{pendingText}</p>
          </li>
        )}
        {showTyping && (
          <li className="cx-row">
            <span className="cx-sender">{chat.shop.name}</span>
            <p className="cx-bubble cx-typing">답장 작성 중…</p>
          </li>
        )}
        <li ref={bottomRef} aria-hidden="true" />
      </ol>

      <div className="cx-chat-footer">
        {error && <p className="cx-error" role="alert">{error}</p>}
        <Composer value={draft} onChange={setDraft} onSend={handleSend} sending={sending} placeholder="메시지 입력" />
      </div>
    </main>
  )
}

export default CustomerApp
