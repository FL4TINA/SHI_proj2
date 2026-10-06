const SOURCE_BADGES = {
  cache: { label: '캐시', className: 'badge badge--cache' },
  llm: { label: 'AI 생성', className: 'badge badge--llm' },
}

function formatSimilarity(value) {
  return value === null || value === undefined ? '-' : value.toFixed(2)
}

// 오른쪽 답장 추천 카드.
// result: 백엔드 응답(POST /messages), loading: 기다리는 중, error: 실패 메시지. 버튼은 F4에서 동작시킨다.
function SuggestionCard({ category, result, loading, error }) {
  const badge = result ? SOURCE_BADGES[result.source] : null

  return (
    <aside className="suggestion-card" aria-label="답장 추천">
      <div className="suggestion-header">
        <h2 className="panel-title">
          답장 추천 <span className="panel-subtitle">· {category}</span>
        </h2>
        {badge && !loading && <span className={badge.className}>{badge.label}</span>}
      </div>

      {/* 상태에 따라 하나만 보여준다: 기다리는 중 → 에러 → 아직 없음 → 결과 */}
      {loading ? (
        <p className="card-status" role="status">
          답장 초안을 만드는 중…
        </p>
      ) : error ? (
        <p className="card-error" role="alert">
          {error}
        </p>
      ) : !result ? (
        <p className="card-status">고객 메시지를 보내면 답장 초안이 여기에 표시됩니다.</p>
      ) : (
        <>
          <dl className="suggestion-meta">
            <div>
              <dt>유사도</dt>
              <dd>{formatSimilarity(result.similarity)}</dd>
            </div>
            <div>
              <dt>비용</dt>
              <dd>{result.cost_krw.toFixed(2)}원</dd>
            </div>
            <div>
              <dt>응답 시간</dt>
              <dd>{(result.latency_ms / 1000).toFixed(1)}초</dd>
            </div>
          </dl>

          {result.skipped_by_filter && (
            <p className="suggestion-note">짧거나 앞 대화에 기대는 메시지라 캐시를 건너뛰었습니다.</p>
          )}

          <ol className="suggestion-list">
            {/* 응답마다 목록 전체가 새로 바뀌고 순서가 바뀌지 않아서, 여기서는 순서 번호를 key로 써도 된다 */}
            {result.suggestions.map((suggestion, index) => (
              <li key={index} className="suggestion">
                {suggestion.text}
              </li>
            ))}
          </ol>
        </>
      )}

      <div className="suggestion-actions">
        <button type="button" className="button button--primary" disabled={!result || loading}>
          이 답장 사용
        </button>
        <button type="button" className="button" disabled={!result || loading}>
          수정 후 사용
        </button>
        <button type="button" className="button" disabled={!result || loading}>
          다른 답장(AI)
        </button>
        <button type="button" className="button button--danger" disabled={!result || loading}>
          거절
        </button>
      </div>
    </aside>
  )
}

export default SuggestionCard
