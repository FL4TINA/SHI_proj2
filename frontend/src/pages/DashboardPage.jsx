import { useEffect, useState } from 'react'
import { getDecisions, getStats } from '../api.js'
import { FEEDBACK_LABELS, formatScore, formatTime, formatWon, reasonLabel } from '../format.js'

// 대시보드: 숫자 카드(GET /api/stats) + 최근 판정 목록(GET /api/decisions)
function DashboardPage() {
  const [stats, setStats] = useState(null)
  const [decisions, setDecisions] = useState([])
  const [loading, setLoading] = useState(true) // 처음 열릴 때는 바로 불러오므로 true로 시작
  const [error, setError] = useState(null)
  const [reloadKey, setReloadKey] = useState(0) // 새로고침 버튼을 누를 때마다 1씩 올려서 effect를 다시 실행

  function reload() {
    setLoading(true) // "불러오는 중" 표시는 새로고침을 일으킨 쪽(버튼)에서 켠다
    setReloadKey((k) => k + 1)
  }

  // 이 화면이 열릴 때(그리고 reloadKey가 바뀔 때마다) 데이터를 불러온다
  useEffect(() => {
    let ignore = false
    Promise.all([getStats(), getDecisions(20)])
      .then(([statsData, decisionsData]) => {
        if (ignore) return
        setStats(statsData)
        setDecisions(decisionsData)
        setError(null)
      })
      .catch((e) => {
        if (!ignore) setError(e.message)
      })
      .finally(() => {
        if (!ignore) setLoading(false)
      })
    // 정리 함수: 응답이 오기 전에 화면을 떠나면 늦게 온 결과를 버린다
    return () => {
      ignore = true
    }
  }, [reloadKey])

  return (
    <section className="page" aria-label="대시보드">
      <div className="page-header">
        <h2 className="page-title">대시보드</h2>
        <button type="button" className="button" onClick={reload} disabled={loading}>
          {loading ? '불러오는 중…' : '새로고침'}
        </button>
      </div>

      {error && (
        <p className="card-error" role="alert">
          {error}
        </p>
      )}

      {stats && <StatTiles stats={stats} />}

      <h3 className="section-title">최근 판정</h3>
      {decisions.length === 0 && !loading ? (
        <p className="card-status">아직 판정 기록이 없습니다. 채팅 응대 화면에서 메시지를 보내 보세요.</p>
      ) : (
        <DecisionTable decisions={decisions} />
      )}
    </section>
  )
}

function StatTiles({ stats }) {
  const hitRate = stats.messages > 0 ? Math.round((stats.cache_hits / stats.messages) * 100) : null
  const tiles = [
    { label: '메시지', value: stats.messages.toLocaleString(), unit: '건', note: '고객 메시지 수' },
    {
      label: '캐시 적중',
      value: stats.cache_hits.toLocaleString(),
      unit: '건',
      note: hitRate === null ? '메시지 없음' : `메시지의 ${hitRate}%`,
    },
    {
      label: 'LLM 호출',
      value: stats.llm_calls.toLocaleString(),
      unit: '회',
      note: `다시 생성 ${stats.regenerations}회 포함`,
    },
    {
      label: '실제 비용',
      value: stats.total_cost_krw.toFixed(2),
      unit: '원',
      note: stats.avg_llm_cost_krw === null ? 'LLM 호출 없음' : `호출당 평균 ${formatWon(stats.avg_llm_cost_krw)}`,
    },
    {
      label: '오늘 AI 비용',
      value: stats.today_llm_cost_krw.toFixed(2),
      unit: '원',
      // 한도를 넘으면 그날은 LLM 대신 기본 안내 답장 (백엔드 LLM_DAILY_BUDGET_KRW, 0이면 한도 없음)
      note: stats.daily_budget_krw > 0 ? `하루 한도 ${formatWon(stats.daily_budget_krw, 0)}` : '하루 한도 없음',
    },
    // 절감 추정: 캐시로 답한 메시지도 LLM을 불렀다면 호출당 평균 비용이 들었을 것으로 본다 (백엔드 /api/stats)
    // LLM 호출이 아직 없으면 평균을 몰라 null → '—'
    {
      label: '절감률',
      value: stats.savings_rate === null ? '—' : (stats.savings_rate * 100).toFixed(1),
      unit: stats.savings_rate === null ? '' : '%',
      note: stats.savings_rate === null ? 'LLM 호출 후 계산' : 'LLM 평균 비용 기준 추정',
    },
    {
      label: '추정 절감액',
      value: stats.estimated_savings_krw === null ? '—' : stats.estimated_savings_krw.toFixed(2),
      unit: stats.estimated_savings_krw === null ? '' : '원',
      note:
        stats.estimated_cost_without_cache_krw === null
          ? 'LLM 호출 후 계산'
          : `캐시가 없었다면 ${formatWon(stats.estimated_cost_without_cache_krw)}`,
    },
  ]

  return (
    <dl className="stat-grid">
      {tiles.map((tile) => (
        <div key={tile.label} className="stat-tile">
          <dt className="stat-label">{tile.label}</dt>
          <dd className="stat-value">
            {tile.value}
            {tile.unit && <span className="stat-unit">{tile.unit}</span>}
          </dd>
          <dd className="stat-note">{tile.note}</dd>
        </div>
      ))}
    </dl>
  )
}

function DecisionTable({ decisions }) {
  return (
    // 화면이 좁으면 표만 가로로 스크롤
    <div className="table-scroll">
      <table className="data-table">
        <thead>
          <tr>
            <th scope="col">시각</th>
            <th scope="col">고객 메시지</th>
            <th scope="col">처리</th>
            <th scope="col" className="num">
              유사도
            </th>
            <th scope="col" className="num">
              확률
            </th>
            <th scope="col" className="num">
              비용
            </th>
            <th scope="col" className="num">
              응답
            </th>
            <th scope="col">사장님 선택</th>
          </tr>
        </thead>
        <tbody>
          {decisions.map((d) => (
            <tr key={d.decision_id}>
              <td className="nowrap">{formatTime(d.created_at)}</td>
              <td className="cell-text">{d.text}</td>
              <td className="nowrap">
                <span className={`badge ${d.source === 'cache' ? 'badge--cache' : 'badge--llm'}`}>
                  {{ cache: '캐시', fallback: '기본 안내' }[d.source] ?? 'AI 생성'}
                </span>
                {/* 판정 이유를 배지 옆에 작게 (다시 생성은 이유가 곧 "다시 생성") */}
                {reasonLabel(d.reason, 'short') && <span className="cell-sub"> {reasonLabel(d.reason, 'short')}</span>}
              </td>
              <td className="num">{formatScore(d.similarity)}</td>
              <td className="num">{formatScore(d.hit_prob)}</td>
              <td className="num">{formatWon(d.cost_krw)}</td>
              <td className="num">{(d.latency_ms / 1000).toFixed(1)}초</td>
              <td className={d.feedback ? '' : 'cell-sub'}>{d.feedback ? FEEDBACK_LABELS[d.feedback] : '미처리'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export default DashboardPage
