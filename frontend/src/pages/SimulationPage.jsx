import { useEffect, useState } from 'react'
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { getSimulation } from '../api.js'
import { useThreshold } from '../threshold.js'

const MIN = 0.5
const MAX = 0.95
const STEP = 0.01

const percent = (value) => `${(value * 100).toFixed(1)}%`

// 곡선에서 기준값과 가장 가까운 행. 0.01 격자 사이 값이면 가장 가까운 격자 행을 쓴다.
function nearestRow(rows, threshold) {
  return rows.reduce((best, row) =>
    Math.abs(row.threshold - threshold) < Math.abs(best.threshold - threshold) ? row : best,
  )
}

// 시뮬레이션 화면: 기준값을 바꾸면 캐시 처리 비율·정밀도와 100건당 결과가 어떻게 달라지는지 보여준다.
// 기준값은 설정 화면과 같은 Context 값이다. 여기서 바꾸면 설정·채팅에도 그대로 적용된다.
function SimulationPage() {
  const { threshold, defaultThreshold, isDefault, setThreshold, resetThreshold } = useThreshold()
  const [data, setData] = useState(null) // { source, model_version, evaluated_on, default_threshold, rows }
  const [error, setError] = useState(null)

  useEffect(() => {
    let ignore = false
    getSimulation()
      .then((body) => {
        if (!ignore) setData(body)
      })
      .catch((e) => {
        if (!ignore) setError(e.message)
      })
    return () => {
      ignore = true
    }
  }, [])

  if (error) {
    return (
      <section className="page">
        <h2 className="page-title">시뮬레이션</h2>
        <p className="card-error" role="alert">
          {error}
        </p>
      </section>
    )
  }
  if (!data || threshold === null) {
    return (
      <section className="page">
        <h2 className="page-title">시뮬레이션</h2>
        <p className="card-status">곡선을 불러오는 중…</p>
      </section>
    )
  }

  const row = nearestRow(data.rows, threshold)
  const exact = Math.abs(row.threshold - threshold) < 1e-9

  return (
    <section className="page">
      <div className="page-header">
        <h2 className="page-title">시뮬레이션</h2>
        {/* 실제 모델이 없으면(mock/none) 임시 곡선이다 */}
        {data.source === 'mock' && (
          <span className="badge badge--llm" title="ML 쪽 validation 곡선을 받으면 교체됩니다">
            임시 데이터
          </span>
        )}
      </div>
      <p className="page-note">
        기준값을 올리면 캐시로 답하는 문의(처리 비율)는 줄고, 그중 맞는 답장의 비율(정밀도)은 올라갑니다. 정밀도는 문의와 캐시의
        의도가 같은지를 기준으로 잰 값이며 답장 내용의 사실 정확도는 아닙니다.
      </p>
      {data.evaluated_on && (
        <p className="page-note">
          모델 {data.model_version}의 과거 검증 자료({data.evaluated_on})로 잰 곡선입니다. 실제 운영 성능과 다를 수 있습니다.
        </p>
      )}

      <div className="simulation-chart">
        <ResponsiveContainer width="100%" height={320}>
          <LineChart data={data.rows} margin={{ top: 8, right: 16, bottom: 8, left: 0 }}>
            <CartesianGrid stroke="var(--line)" strokeDasharray="3 3" />
            <XAxis
              dataKey="threshold"
              type="number"
              domain={[MIN, MAX]}
              ticks={[0.5, 0.6, 0.7, 0.8, 0.9]}
              tickFormatter={(value) => value.toFixed(2)}
            />
            <YAxis domain={[0, 1]} tickFormatter={(value) => `${Math.round(value * 100)}%`} width={48} />
            <Tooltip
              formatter={(value) => percent(value)}
              labelFormatter={(value) => `기준값 ${Number(value).toFixed(2)}`}
            />
            <Legend />
            <Line
              type="monotone"
              dataKey="hit_rate"
              name="처리 비율 (캐시로 답한 비율)"
              stroke="var(--accent)"
              strokeWidth={2}
              dot={false}
            />
            <Line
              type="monotone"
              dataKey="accuracy"
              name="정밀도 (그중 맞은 비율)"
              stroke="var(--cache)"
              strokeWidth={2}
              dot={false}
            />
            {/* 기본값과 지금 기준값 위치 */}
            <ReferenceLine x={defaultThreshold} stroke="var(--llm)" strokeDasharray="4 4" label="기본값" />
            {!isDefault && <ReferenceLine x={threshold} stroke="var(--ink)" strokeDasharray="2 2" label="지금" />}
          </LineChart>
        </ResponsiveContainer>
      </div>

      <div className="settings-card">
        <div className="settings-slider">
          <input
            type="range"
            min={MIN}
            max={MAX}
            step={STEP}
            value={threshold}
            onChange={(event) => setThreshold(Number(event.target.value))}
            aria-label="캐시 적중 기준값"
          />
          <span className="settings-value">{threshold.toFixed(2)}</span>
          <button type="button" className="button" onClick={resetThreshold} disabled={isDefault}>
            기본값으로
          </button>
        </div>
        <p className="page-note">
          {isDefault ? `기본값 ${defaultThreshold} 사용 중` : '직접 고른 값 사용 중 (설정·채팅 화면에도 적용됩니다)'}
          {!exact && ` · 아래 숫자는 가장 가까운 ${row.threshold.toFixed(2)} 기준`}
        </p>

        <dl className="simulation-numbers">
          <div>
            <dt>100건당 맞는 캐시 답장</dt>
            <dd className="simulation-number--good">{row.correct_per_100.toFixed(1)}</dd>
          </div>
          <div>
            <dt>100건당 틀린 캐시 답장</dt>
            <dd className="simulation-number--bad">{row.wrong_per_100.toFixed(1)}</dd>
          </div>
          <div>
            <dt>100건당 LLM 호출</dt>
            <dd>{row.llm_per_100.toFixed(1)}</dd>
          </div>
          <div>
            <dt>처리 비율 / 정밀도</dt>
            <dd>
              {percent(row.hit_rate)} / {percent(row.accuracy)}
            </dd>
          </div>
        </dl>
        <p className="page-note">LLM 호출 수는 캐시로 답하지 않은 문의를 모두 LLM으로 보낸다고 가정한 값입니다.</p>
      </div>
    </section>
  )
}

export default SimulationPage
