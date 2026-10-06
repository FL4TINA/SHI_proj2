// 아직 만들지 않은 화면 자리 (시뮬레이션, 설정 → F6)
function PlaceholderPage({ title, children }) {
  return (
    <section className="page">
      <h2 className="page-title">{title}</h2>
      <div className="placeholder">{children}</div>
    </section>
  )
}

export default PlaceholderPage
