import { useState } from 'react'
import { INQUIRY_LABELS, formatListTime } from '../format.js'

// 목록 위 필터 버튼 순서. 'all'은 전체
const FILTERS = ['all', 'delivery', 'refund', 'purchase', 'question']

// 마지막 메시지 미리보기 앞에 붙이는 말 (고객 메시지는 없음)
const PREVIEW_PREFIX = { owner: '나: ', bot: 'AI: ' }

// 왼쪽 고객 목록 (메신저의 채팅방 목록처럼).
// 목록(conversations)과 선택된 고객(selectedId)은 부모(App)가 가지고, 고르면 onSelect로 알려준다.
// disabled: 답장을 기다리는 중에는 다른 고객으로 바꾸지 못하게 한다 (응답이 엉뚱한 고객 화면에 붙지 않게)
// 각 고객에 업종과 문의 구분(가장 최근 고객 메시지 기준, 백엔드 inquiry.py)을 태그로 보여주고, 문의 구분으로 골라 볼 수 있다.
// 회원(고객 화면에서 로그인)은 이름 아래에 이메일과 [회원], 그 밖(게스트, 사장님 화면에서 만든 시연 대화)은 [게스트] (2026-10-14)
function CustomerList({ conversations, selectedId, onSelect, onCreate, disabled, error }) {
  const [filter, setFilter] = useState('all') // 필터는 이 목록 안에서만 쓰는 상태라 여기서 가진다

  // 구분별 고객 수 (버튼에 표시). 아직 고객 메시지가 없는 대화는 '전체'에만 센다
  const counts = { all: conversations.length }
  for (const conversation of conversations) {
    if (conversation.inquiry_type) counts[conversation.inquiry_type] = (counts[conversation.inquiry_type] ?? 0) + 1
  }
  const visible = filter === 'all' ? conversations : conversations.filter((c) => c.inquiry_type === filter)

  return (
    <nav className="customer-list" aria-label="고객 목록">
      <div className="customer-list-header">
        <h2 className="panel-title">고객</h2>
        <button type="button" className="button" onClick={onCreate} disabled={disabled}>
          + 새 고객
        </button>
      </div>

      <div className="inquiry-filter" role="group" aria-label="문의 구분으로 보기">
        {FILTERS.map((key) => (
          <button
            key={key}
            type="button"
            className={`filter-chip ${filter === key ? 'filter-chip--active' : ''}`}
            aria-pressed={filter === key}
            onClick={() => setFilter(key)}
          >
            {key === 'all' ? '전체' : INQUIRY_LABELS[key]} {counts[key] ?? 0}
          </button>
        ))}
      </div>

      {error && (
        <p className="card-error" role="alert">
          {error}
        </p>
      )}

      {visible.length === 0 && conversations.length > 0 && <p className="card-status">해당하는 고객이 없습니다.</p>}

      <ul className="customer-items">
        {visible.map((conversation) => {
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
                {conversation.customer_email && <span className="customer-email">{conversation.customer_email}</span>}
                <span className="customer-tags">
                  <span className={`tag ${conversation.customer_email ? 'tag--member' : 'tag--guest'}`}>
                    {conversation.customer_email ? '회원' : '게스트'}
                  </span>
                  {conversation.category && <span className="tag">{conversation.category}</span>}
                  {conversation.inquiry_type && (
                    <span className={`tag tag--${conversation.inquiry_type}`}>
                      {INQUIRY_LABELS[conversation.inquiry_type]}
                    </span>
                  )}
                  {/* 자동 답장 켜짐(AI가 바로 답함) / 꺼짐(사장님이 직접 응대) */}
                  <span className={`tag ${conversation.auto_reply ? 'tag--auto' : 'tag--manual'}`}>
                    {conversation.auto_reply ? '자동' : '직접'}
                  </span>
                </span>
                <span className="customer-preview">
                  {last ? `${PREVIEW_PREFIX[last.role] ?? ''}${last.text}` : '새 대화'}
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
