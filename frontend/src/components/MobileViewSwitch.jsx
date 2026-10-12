// 좁은 화면(휴대폰)에서 채팅 탭의 세 화면 중 하나만 크게 보여주는 전환 버튼 (메신저 앱처럼).
// 넓은 화면에서는 CSS로 숨기고 세 화면을 나란히 보여준다 (App.css의 .mobile-switch).
// value: 'customers' | 'chat' | 'suggestion', onChange(새 값)
// waitingCount: 답장 대기 중인 고객 수, hasSuggestion: 아직 처리하지 않은 답장 추천이 있는지
const VIEWS = [
  { id: 'customers', label: '고객' },
  { id: 'chat', label: '대화' },
  { id: 'suggestion', label: '추천' },
]

function MobileViewSwitch({ value, onChange, waitingCount, hasSuggestion, pending }) {
  return (
    <div className="mobile-switch" role="tablist" aria-label="채팅 화면 전환">
      {VIEWS.map((view) => {
        const active = view.id === value
        // 버튼 옆 작은 표시: 고객은 답장 대기 수, 추천은 새 추천(●) 또는 만드는 중(…)
        let badge = null
        if (view.id === 'customers' && waitingCount > 0) badge = waitingCount
        if (view.id === 'suggestion' && pending) badge = '…'
        else if (view.id === 'suggestion' && hasSuggestion && !active) badge = '●'
        return (
          <button
            key={view.id}
            type="button"
            role="tab"
            aria-selected={active}
            className={`mobile-switch-button ${active ? 'mobile-switch-button--active' : ''}`}
            onClick={() => onChange(view.id)}
          >
            {view.label}
            {badge !== null && <span className="mobile-switch-badge">{badge}</span>}
          </button>
        )
      })}
    </div>
  )
}

export default MobileViewSwitch
