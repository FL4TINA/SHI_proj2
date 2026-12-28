import { useEffect, useState } from 'react'
import { getLogs } from '../api.js'
import { formatTime } from '../format.js'

const TYPE_LABELS = {
  conversation: '대화 생성',
  message: '메시지',
  decision: '판정',
  llm_call: 'LLM 호출',
  regenerate: '다시 생성',
  feedback: '피드백',
  model_reload: '모델 교체',
  error: '오류',
}

const AUTO_REFRESH_MS = 3000

// 처리 이력 로그 (GET /api/logs): 최신이 위
function LogPage() {
  const [type, setType] = useState('') // '' = 전체
  const [autoRefresh, setAutoRefresh] = useState(false)
  const [logs, setLogs] = useState([])
  const [loading, setLoading] = useState(true) // 처음 열릴 때는 바로 불러오므로 true로 시작
  const [error, setError] = useState(null)
  const [reloadKey, setReloadKey] = useState(0)

  // "불러오는 중" 표시는 다시 불러오게 만든 쪽(필터·버튼)에서 켠다. 자동 새로고침은 조용히 불러온다
  function reload() {
    setLoading(true)
    setReloadKey((k) => k + 1)
  }

  function changeType(nextType) {
    setLoading(true)
    setType(nextType)
  }

  // 화면이 열릴 때, 종류 필터를 바꿀 때, 새로고침할 때 불러온다
  useEffect(() => {
    let ignore = false
    getLogs({ limit: 200, type: type || undefined })
      .then((data) => {
        if (ignore) return
        setLogs(data)
        setError(null)
      })
      .catch((e) => {
        if (!ignore) setError(e.message)
      })
      .finally(() => {
        if (!ignore) setLoading(false)
      })
    return () => {
      ignore = true
    }
  }, [type, reloadKey])

  // 자동 새로고침: 켜져 있는 동안 3초마다 reloadKey를 올린다.
  // 정리 함수로 타이머를 멈추지 않으면, 끄거나 다른 탭으로 가도 계속 요청을 보낸다.
  useEffect(() => {
    if (!autoRefresh) return
    const timer = setInterval(() => setReloadKey((k) => k + 1), AUTO_REFRESH_MS)
    return () => clearInterval(timer)
  }, [autoRefresh])

  return (
    <section className="page" aria-label="처리 이력 로그">
      <div className="page-header">
        <h2 className="page-title">처리 이력 로그</h2>
        <div className="page-controls">
          <label className="control">
            <span className="control-label">종류</span>
            <select value={type} onChange={(event) => changeType(event.target.value)}>
              <option value="">전체</option>
              {Object.entries(TYPE_LABELS).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label className="control">
            <input type="checkbox" checked={autoRefresh} onChange={(event) => setAutoRefresh(event.target.checked)} />
            <span>자동 새로고침(3초)</span>
          </label>
          <button type="button" className="button" onClick={reload} disabled={loading}>
            새로고침
          </button>
        </div>
      </div>

      <p className="page-note">서버 메모리에 최근 5000개까지 저장되며, 백엔드를 다시 켜면 사라집니다 (DB 연결 전 임시).</p>

      {error && (
        <p className="card-error" role="alert">
          {error}
        </p>
      )}

      {logs.length === 0 && !loading ? (
        <p className="card-status">기록이 없습니다.</p>
      ) : (
        <ol className="log-list">
          {logs.map((log) => (
            <li key={log.id} className={`log-item log-item--${log.type}`}>
              <time className="log-time" dateTime={log.created_at}>
                {formatTime(log.created_at)}
              </time>
              <span className="log-type">{TYPE_LABELS[log.type]}</span>
              <div className="log-body">
                <p className="log-message">
                  {log.decision_id !== null && <span className="log-ref">#{log.decision_id}</span>}
                  {log.message}
                </p>
                {Object.keys(log.data).length > 0 && (
                  <details className="log-data">
                    <summary>세부 값</summary>
                    <pre>{JSON.stringify(log.data, null, 2)}</pre>
                  </details>
                )}
              </div>
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}

export default LogPage
