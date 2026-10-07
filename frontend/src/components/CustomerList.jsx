import { formatListTime } from '../format.js'

// 왼쪽 고객 목록 (메신저의 채팅방 목록처럼).
// 목록(conversations)과 선택된 고객(selectedId)은 부모(App)가 가지고, 고르면 onSelect로 알려준다.
// disabled: 답장을 기다리는 중에는 다른 고객으로 바꾸지 못하게 한다 (응답이 엉뚱한 고객 화면에 붙지 않게)
function CustomerList({ conversations, selectedId, onSelect, onCreate, disabled, error }) {
  return (
    <nav className="customer-list" aria-label="고객 목록">
      <div className="customer-list-header">
        <h2 className="panel-title">고객</h2>
        <button type="button" className="button" onClick={onCreate} disabled={disabled}>
          + 새 고객
        </button>
      </div>

      {error && (
        <p className="card-error" role="alert">
          {error}
        </p>
      )}

      <ul className="customer-items">
        {conversations.map((conversation) => {
          const selected = conversation.conversation_id === selectedId
          const last = conversation.last_message
          return (
            <li key={conversation.conversation_id}>
              <button
                type="button"
                className={`customer-item ${selected ? 'customer-item--selected' : ''}`}
                aria-current={selected ? 'true' : undefined}
                onClick={() => onSelect(conversation.conversation_id)}
                disabled={disabled && !selected}
              >
                <span className="customer-name">{conversation.customer_name}</span>
                <span className="customer-time">{formatListTime(conversation.updated_at)}</span>
                <span className="customer-preview">
                  {last ? `${last.role === 'owner' ? '나: ' : ''}${last.text}` : '새 대화'}
                </span>
                {/* 마지막 메시지가 고객 메시지면 = 사장님이 아직 답하지 않은 대화 */}
                {conversation.waiting && (
                  <span className="customer-waiting" aria-label="답장 대기">
                    답장 대기
                  </span>
                )}
              </button>
            </li>
          )
        })}
      </ul>
    </nav>
  )
}

export default CustomerList
