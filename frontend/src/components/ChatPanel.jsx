import { useEffect, useRef, useState } from 'react'

const ROLE_LABELS = { customer: '고객', owner: '사장님' }

// 왼쪽 대화 내역 + 입력창.
// 대화 목록(messages)은 부모가 주고, 전송할 글은 onSend로 부모에게 넘긴다.
// 입력 중인 글자(draft)는 이 컴포넌트 안에서만 쓰므로 여기서 상태로 가진다.
// sending: 답장을 기다리는 중이면 true. 그동안은 다시 보내지 못하게 한다.
// examples: 눌러서 바로 보내는 예시 문장들
// customerName: 왼쪽 목록에서 고른 고객 이름 (제목에 표시)
function ChatPanel({ customerName, messages, onSend, sending, examples = [] }) {
  const [draft, setDraft] = useState('')
  const listRef = useRef(null)

  // 메시지가 늘어나면 목록을 맨 아래로 스크롤한다 (useEffect는 F5에서 자세히)
  useEffect(() => {
    const list = listRef.current
    if (list) list.scrollTop = list.scrollHeight
  }, [messages])

  function handleSubmit(event) {
    event.preventDefault() // form의 기본 동작(페이지 새로고침)을 막는다
    const text = draft.trim()
    if (!text || sending) return
    onSend(text)
    setDraft('')
  }

  return (
    <section className="chat-panel" aria-label="대화 내역">
      <h2 className="panel-title">{customerName ?? '대화 내역'}</h2>

      <ul className="message-list" ref={listRef}>
        {messages.length === 0 && <li className="message-empty">고객 메시지를 입력해 대화를 시작하세요.</li>}
        {messages.map((message) => (
          <li key={message.id} className={`message message--${message.role}`}>
            <span className="message-role">{ROLE_LABELS[message.role]}</span>
            <p className="message-bubble">{message.text}</p>
          </li>
        ))}
      </ul>

      {examples.length > 0 && (
        <div className="example-row">
          <span className="example-label">예시</span>
          {examples.map((example) => (
            <button
              key={example}
              type="button"
              className="example-chip"
              onClick={() => onSend(example)}
              disabled={sending}
            >
              {example}
            </button>
          ))}
        </div>
      )}

      {/* 버튼을 누르거나 입력창에서 Enter를 치면 onSubmit이 실행된다 */}
      <form className="composer" onSubmit={handleSubmit}>
        <input
          className="composer-input"
          type="text"
          placeholder="고객 메시지 입력 (시연용)"
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
        />
        <button type="submit" className="button button--primary" disabled={!draft.trim() || sending}>
          {sending ? '전송 중…' : '전송'}
        </button>
      </form>
    </section>
  )
}

export default ChatPanel
