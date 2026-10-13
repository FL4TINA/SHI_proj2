import { useEffect, useRef, useState } from 'react'

// 말풍선 이름표. bot = 자동 답장(AI). 고객 화면에서는 bot·owner 모두 가게 이름으로 보이지만, 여기서는 구분한다
const ROLE_LABELS = { customer: '고객', owner: '사장님', bot: 'AI 자동 답장' }

// 입력창 모드: 사장님 직접 메시지(기본) / 시연용 고객 메시지 (실제 고객은 /chat 화면에서 보낸다)
const MODES = {
  owner: { label: '사장님으로 보내기', placeholder: '고객에게 직접 답장하기' },
  customer: { label: '고객으로 입력 (시연)', placeholder: '고객 메시지 입력 (시연용)' },
}

// 가운데 대화 내역 + 입력창.
// 대화 목록(messages)은 부모가 주고, 보낼 글은 onSendOwner / onSendCustomer로 부모에게 넘긴다.
// 입력 중인 글자(draft)와 입력창 모드는 이 컴포넌트 안에서만 쓰므로 여기서 상태로 가진다.
// sending: 처리 중이면 true. 그동안은 다시 보내지 못하게 한다.
// examples: 눌러서 바로 보내는 예시 문장들 (고객 메시지로 보낸다)
// autoReply / onToggleAutoReply: 이 고객의 자동 답장 켜짐 여부와 스위치
// typing: AI 답장 작성 중 (실시간 연결로 받는다)
// customerEmail: 회원(고객 화면에서 로그인)이면 이메일, 게스트면 없음
function ChatPanel({
  customerName,
  customerEmail,
  messages,
  onSendOwner,
  onSendCustomer,
  sending,
  examples = [],
  autoReply,
  onToggleAutoReply,
  typing,
}) {
  const [draft, setDraft] = useState('')
  const [mode, setMode] = useState('owner')
  const listRef = useRef(null)

  // 메시지가 늘어나거나 작성 중 표시가 생기면 목록을 맨 아래로 스크롤한다
  useEffect(() => {
    const list = listRef.current
    if (list) list.scrollTop = list.scrollHeight
  }, [messages, typing])

  function handleSubmit(event) {
    event.preventDefault() // form의 기본 동작(페이지 새로고침)을 막는다
    const text = draft.trim()
    if (!text || sending) return
    if (mode === 'owner') onSendOwner(text)
    else onSendCustomer(text)
    setDraft('')
  }

  return (
    <section className="chat-panel" aria-label="대화 내역">
      <div className="chat-header">
        <h2 className="panel-title">
          {customerName ?? '대화 내역'}
          {customerEmail && <span className="panel-subtitle"> · {customerEmail}</span>}
        </h2>
        {/* 이 고객만 자동 답장을 켜고 끈다. 끄면 지금까지처럼 추천을 골라 보낸다 */}
        <button
          type="button"
          role="switch"
          aria-checked={autoReply}
          className={`auto-switch ${autoReply ? 'auto-switch--on' : ''}`}
          onClick={onToggleAutoReply}
          disabled={customerName === undefined}
        >
          <span className="auto-switch-track" aria-hidden="true">
            <span className="auto-switch-thumb" />
          </span>
          자동 답장 {autoReply ? '켜짐' : '꺼짐'}
        </button>
      </div>

      <ul className="message-list" ref={listRef}>
        {messages.length === 0 && <li className="message-empty">아직 메시지가 없습니다. 고객 화면(/chat)에서 문의가 오면 여기에 바로 표시됩니다.</li>}
        {messages.map((message) => (
          <li key={message.id} className={`message message--${message.role}`}>
            <span className="message-role">{ROLE_LABELS[message.role] ?? message.role}</span>
            <p className="message-bubble">{message.text}</p>
          </li>
        ))}
        {typing && (
          <li className="message message--bot">
            <span className="message-role">{ROLE_LABELS.bot}</span>
            <p className="message-bubble message-bubble--typing">답장 작성 중…</p>
          </li>
        )}
      </ul>

      {mode === 'customer' && examples.length > 0 && (
        <div className="example-row">
          <span className="example-label">예시</span>
          {examples.map((example) => (
            <button
              key={example}
              type="button"
              className="example-chip"
              onClick={() => onSendCustomer(example)}
              disabled={sending}
            >
              {example}
            </button>
          ))}
        </div>
      )}

      <div className="composer-modes" role="group" aria-label="보내는 사람">
        {Object.entries(MODES).map(([key, { label }]) => (
          <button
            key={key}
            type="button"
            className={`filter-chip ${mode === key ? 'filter-chip--active' : ''}`}
            aria-pressed={mode === key}
            onClick={() => setMode(key)}
          >
            {label}
          </button>
        ))}
      </div>

      {/* 버튼을 누르거나 입력창에서 Enter를 치면 onSubmit이 실행된다 */}
      <form className={`composer composer--${mode}`} onSubmit={handleSubmit}>
        <input
          className="composer-input"
          type="text"
          placeholder={MODES[mode].placeholder}
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
        />
        <button type="submit" className="button button--primary" disabled={!draft.trim() || sending}>
          {sending ? '처리 중…' : '전송'}
        </button>
      </form>
    </section>
  )
}

export default ChatPanel
