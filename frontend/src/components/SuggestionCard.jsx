import { useState } from 'react'
import { formatScore, percentBand, reasonLabel } from '../format.js'
import { findSlots, matchesTemplate } from '../slots.js'
import SlotText from './SlotText.jsx'

const PENDING_MESSAGES = {
  send: '답장 초안을 만드는 중…',
  sendAuto: 'AI가 자동 답장을 보내는 중…',
  regenerate: '새 AI 답장을 만드는 중…',
}

// 자동 답장이 켜진 고객: 추천을 고르지 않고 AI가 바로 보낸다
const AUTO_REPLY_NOTICE = '자동 답장이 켜져 있어 AI가 바로 답합니다. 추천을 직접 고르려면 대화 위의 "자동 답장"을 끄세요.'

function badgeFor(result) {
  if (result.source === 'cache') return { label: '캐시 · 비용 0원', className: 'badge badge--cache' }
  // 하루 AI 비용 한도를 넘어 LLM 대신 기본 안내 문구 (백엔드 pipeline.FALLBACK_REPLY)
  if (result.source === 'fallback') return { label: '기본 안내 · 비용 0원', className: 'badge badge--llm' }
  return { label: `AI 생성 · 비용 ${result.cost_krw.toFixed(2)}원`, className: 'badge badge--llm' }
}

// 오른쪽 답장 추천 카드.
// pending: 'send' | 'regenerate' | 'feedback' | null (무엇을 기다리는 중인지)
// notice: 답장을 보냈거나 거절한 뒤 보여줄 안내
// autoReply: 이 고객의 자동 답장이 켜져 있으면 추천 대신 안내를 보여준다
function SuggestionCard({ category, result, pending, error, notice, autoReply, onUse, onRegenerate, onReject }) {
  const waiting = pending === 'send' || pending === 'regenerate'
  const waitingMessage = pending === 'send' && autoReply ? PENDING_MESSAGES.sendAuto : PENDING_MESSAGES[pending]
  const badge = result && !waiting ? badgeFor(result) : null

  return (
    <aside className="suggestion-card" aria-label="답장 추천">
      <div className="suggestion-header">
        <h2 className="panel-title">
          답장 추천 <span className="panel-subtitle">· {category}</span>
        </h2>
        {badge && <span className={badge.className}>{badge.label}</span>}
      </div>

      {/* 상태에 따라 하나만 보여준다 */}
      {waiting ? (
        <p className="card-status" role="status">
          {waitingMessage}
        </p>
      ) : result ? (
        // key가 바뀌면(새 추천) 컴포넌트를 새로 만들어서, 고른 답장·편집 상태가 초기화된다
        <SuggestionResult
          key={result.decision_id}
          result={result}
          busy={pending === 'feedback'}
          error={error}
          onUse={onUse}
          onRegenerate={onRegenerate}
          onReject={onReject}
        />
      ) : error ? (
        <p className="card-error" role="alert">
          {error}
        </p>
      ) : (
        <>
          {notice && <p className="card-status">{notice}</p>}
          {autoReply ? (
            <p className="card-status">{AUTO_REPLY_NOTICE}</p>
          ) : (
            !notice && <p className="card-status">고객 메시지가 오면 답장 초안이 여기에 표시됩니다.</p>
          )}
        </>
      )}
    </aside>
  )
}

// 캐시 답장 카드 위의 "적중 확률 n%" 박스. 10% 단위로 배경색이 바뀐다 (App.css의 .match-badge--0 ~ 9).
// AI 생성 답장은 캐시에서 온 답장이 아니라서 붙이지 않는다.
function MatchBadge({ result }) {
  if (result.source !== 'cache' || result.hit_prob === null) return null
  const { percent, band } = percentBand(result.hit_prob)
  return <span className={`match-badge match-badge--${band}`}>적중 확률 {percent}%</span>
}

function SuggestionResult({ result, busy, error, onUse, onRegenerate, onReject }) {
  const [selected, setSelected] = useState(0)
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState('')
  const [hint, setHint] = useState(null)

  const chosen = result.suggestions[selected]
  // 고친 게 없거나 빈칸만 채웠으면 "그 답장을 사용"한 것으로 기록한다
  const usedAction = result.source === 'cache' ? `template_${selected + 1}` : 'llm'

  function openEditor(message) {
    setDraft(chosen.text)
    setHint(message)
    setEditing(true)
  }

  function handleUse() {
    if (findSlots(chosen.text).length > 0) {
      openEditor('노란 빈칸을 실제 내용으로 바꾼 뒤 사용해 주세요.')
      return
    }
    onUse(chosen.text, usedAction)
  }

  function handleSubmitEdit(event) {
    event.preventDefault()
    const text = draft.trim()
    if (!text) {
      setHint('답장 내용을 입력해 주세요.')
      return
    }
    if (findSlots(text).length > 0) {
      setHint('아직 채우지 않은 빈칸이 있습니다.')
      return
    }
    onUse(text, matchesTemplate(chosen.text, text) ? usedAction : 'edited')
  }

  const remaining = findSlots(draft)

  return (
    <>
      <dl className="suggestion-meta">
        <div>
          <dt>유사도</dt>
          <dd>{formatScore(result.similarity)}</dd>
        </div>
        <div>
          <dt>적중 확률</dt>
          <dd>{formatScore(result.hit_prob)}</dd>
        </div>
        <div>
          <dt>응답 시간</dt>
          <dd>{(result.latency_ms / 1000).toFixed(1)}초</dd>
        </div>
      </dl>

      {/* 판정 이유: 왜 캐시 답장인지 / 왜 AI 답장인지 (예전 기록은 이유가 없어 표시하지 않는다) */}
      {reasonLabel(result.reason) && <p className="suggestion-note">판정: {reasonLabel(result.reason)}</p>}

      {editing ? (
        <form className="suggestion-editor" onSubmit={handleSubmitEdit}>
          <label className="editor-label" htmlFor="reply-editor">
            보낼 답장
          </label>
          <textarea
            id="reply-editor"
            className="editor-textarea"
            rows={4}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            autoFocus
          />
          {remaining.length > 0 ? (
            <p className="editor-hint">
              {hint ?? '빈칸을 채워 주세요.'} 남은 빈칸: <strong>{remaining.join(' ')}</strong>
            </p>
          ) : (
            hint && <p className="editor-hint editor-hint--ok">빈칸을 모두 채웠습니다.</p>
          )}
          <div className="editor-actions">
            <button type="submit" className="button button--primary" disabled={busy}>
              사용
            </button>
            <button type="button" className="button" onClick={() => setEditing(false)} disabled={busy}>
              취소
            </button>
          </div>
        </form>
      ) : (
        <ol className="suggestion-list">
          {/* 응답마다 목록 전체가 새로 바뀌고 순서가 바뀌지 않아서, 여기서는 순서 번호를 key로 써도 된다 */}
          {result.suggestions.map((suggestion, index) =>
            result.suggestions.length > 1 ? (
              // 답장이 2개 이상이면 눌러서 고른다 (캐시 적중이어도 같은 답장은 백엔드가 합쳐서 1개만 올 수 있다)
              <li key={index}>
                <button
                  type="button"
                  className={`suggestion suggestion--choice ${index === selected ? 'suggestion--selected' : ''}`}
                  aria-pressed={index === selected}
                  onClick={() => setSelected(index)}
                >
                  <span className="suggestion-number">{index + 1}</span>
                  <span className="suggestion-body">
                    <MatchBadge result={result} />
                    <SlotText text={suggestion.text} />
                  </span>
                </button>
              </li>
            ) : (
              <li key={index} className="suggestion suggestion-body">
                <MatchBadge result={result} />
                <SlotText text={suggestion.text} />
              </li>
            ),
          )}
        </ol>
      )}

      {error && (
        <p className="card-error" role="alert">
          {error}
        </p>
      )}

      {!editing && (
        <div className="suggestion-actions">
          <button type="button" className="button button--primary" onClick={handleUse} disabled={busy}>
            이 답장 사용
          </button>
          <button type="button" className="button" onClick={() => openEditor(null)} disabled={busy}>
            수정 후 사용
          </button>
          <button type="button" className="button" onClick={onRegenerate} disabled={busy}>
            다른 답장(AI)
          </button>
          <button type="button" className="button button--danger" onClick={onReject} disabled={busy}>
            거절
          </button>
        </div>
      )}
    </>
  )
}

export default SuggestionCard
