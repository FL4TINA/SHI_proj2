import { useEffect, useState } from 'react'
import { getMyChats } from './customerApi.js'

// 오늘이면 시각(오후 2:05), 아니면 날짜(10월 11일)
function formatWhen(iso) {
  const date = new Date(iso)
  if (date.toDateString() === new Date().toDateString()) {
    return date.toLocaleTimeString('ko-KR', { hour: 'numeric', minute: '2-digit' })
  }
  return date.toLocaleDateString('ko-KR', { month: 'long', day: 'numeric' })
}

// 내 문의 기록 (로그인한 고객만). 시작 화면에 나올 때마다 다시 불러온다 → 방금 한 문의가 맨 위에.
// onOpen(기록 한 줄): 그 대화를 연다, onExpired(): 로그인 토큰이 맞지 않음
function ChatHistory({ customerToken, onOpen, onExpired }) {
  const [items, setItems] = useState(null) // null = 불러오는 중
  const [error, setError] = useState(null)

  useEffect(() => {
    let ignore = false
    getMyChats(customerToken)
      .then((list) => {
        if (!ignore) setItems(list)
      })
      .catch((e) => {
        if (ignore) return
        if (e.status === 401) onExpired()
        else setError(e.message)
      })
    return () => {
      ignore = true
    }
  }, [customerToken, onExpired])

  return (
    <section className="cx-history" aria-label="내 문의 기록">
      <h2 className="cx-history-title">내 문의 기록</h2>
      {error && <p className="cx-error">{error}</p>}
      {!error && items === null && <p className="cx-history-empty">불러오는 중…</p>}
      {items?.length === 0 && <p className="cx-history-empty">아직 문의 기록이 없어요</p>}
      {items?.length > 0 && (
        <ul className="cx-history-list">
          {items.map((item) => (
            <li key={item.conversation_id}>
              <button type="button" className="cx-history-item" onClick={() => onOpen(item)}>
                <span className="cx-avatar" aria-hidden="true">{item.shop.name[0]}</span>
                <span className="cx-history-body">
                  <span className="cx-history-head">
                    <span className="cx-history-shop">{item.shop.name}</span>
                    <span className="cx-history-when">{formatWhen(item.updated_at)}</span>
                  </span>
                  <span className="cx-history-preview">
                    {item.last_message
                      ? `${item.last_message.role === 'customer' ? '나: ' : ''}${item.last_message.text}`
                      : '메시지 없음'}
                  </span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

export default ChatHistory
