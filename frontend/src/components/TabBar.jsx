// 상단 탭. 어떤 탭이 열려 있는지(value)는 부모(App)가 가지고, 누르면 onChange로 알려준다.
function TabBar({ tabs, value, onChange }) {
  return (
    <nav className="tab-bar" role="tablist" aria-label="화면 선택">
      {tabs.map((tab) => (
        <button
          key={tab.id}
          type="button"
          role="tab"
          aria-selected={tab.id === value}
          className={`tab ${tab.id === value ? 'tab--active' : ''}`}
          onClick={() => onChange(tab.id)}
        >
          {tab.label}
        </button>
      ))}
    </nav>
  )
}

export default TabBar
