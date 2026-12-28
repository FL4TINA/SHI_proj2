import { useThreshold } from '../threshold.js'

const MIN = 0.5
const MAX = 0.95
const STEP = 0.01

// 설정 화면: 캐시 적중 기준값. 값은 Context(전역 상태)에 있어서 채팅·시뮬레이션 화면이 같은 값을 쓴다.
function SettingsPage() {
  const { threshold, defaultThreshold, isDefault, setThreshold, resetThreshold, error } = useThreshold()

  return (
    <section className="page">
      <div className="page-header">
        <h2 className="page-title">설정</h2>
      </div>

      <div className="settings-card">
        <h3 className="settings-title">캐시 적중 기준값</h3>
        <p className="page-note">
          고객 문의가 저장된 답장 틀(캐시)과 같은 질문일 확률이 이 값 이상이면 캐시 답장을 추천합니다. 채팅 화면에서 메시지를 보낼
          때마다 이 값을 함께 보냅니다.
        </p>

        {error && (
          <p className="card-error" role="alert">
            기본값을 불러오지 못했습니다: {error}
          </p>
        )}

        {threshold === null ? (
          <p className="card-status">기본값을 불러오는 중…</p>
        ) : (
          <>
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
            </div>

            <div className="settings-status">
              {isDefault ? (
                <span>
                  기본값 <strong>{defaultThreshold}</strong> 사용 중
                </span>
              ) : (
                <span>
                  직접 고른 값 <strong>{threshold.toFixed(2)}</strong> 사용 중 (기본값 {defaultThreshold})
                </span>
              )}
              <button type="button" className="button" onClick={resetThreshold} disabled={isDefault}>
                기본값으로
              </button>
            </div>

            {!isDefault && (
              <p className="settings-warning" role="note">
                ⚠️ 기본값은 ML 검증 자료에서 정밀도 95%를 목표로 고른 값입니다. 다른 값에서는 이 목표가 보장되지 않습니다.
              </p>
            )}

            <ul className="settings-help">
              <li>
                <strong>낮추면</strong> 캐시 답장을 더 자주 써서 LLM 비용이 줄지만, 질문과 맞지 않는 답장도 늘어납니다.
              </li>
              <li>
                <strong>높이면</strong> 맞는 답장만 남지만, LLM으로 가는 문의가 늘어 비용이 늘어납니다.
              </li>
              <li>고른 값은 이 브라우저에 저장되어 새로고침해도 유지됩니다.</li>
            </ul>
          </>
        )}
      </div>
    </section>
  )
}

export default SettingsPage
