// 오른쪽 답장 추천 카드. 아직 예시 데이터이고 버튼은 동작하지 않는다 (F3에서 실제 응답, F4에서 버튼).
// category: 부모(App)가 가진 현재 업종. 드롭다운을 바꾸면 여기 표시도 같이 바뀐다.
function SuggestionCard({ category }) {
  return (
    <aside className="suggestion-card" aria-label="답장 추천">
      <div className="suggestion-header">
        <h2 className="panel-title">
          답장 추천 <span className="panel-subtitle">· {category}</span>
        </h2>
        <span className="badge badge--cache">캐시</span>
      </div>

      <dl className="suggestion-meta">
        <div>
          <dt>유사도</dt>
          <dd>0.91</dd>
        </div>
        <div>
          <dt>비용</dt>
          <dd>0원</dd>
        </div>
      </dl>

      <ol className="suggestion-list">
        {/* JSX에서 { }는 자바스크립트 자리라서, 글자 그대로의 {날짜}는 {'{날짜}'}로 쓴다 */}
        <li className="suggestion">주문하신 꽃다발은 {'{날짜}'} {'{시간}'}까지 받아보실 수 있습니다.</li>
        <li className="suggestion">배송 가능 시간 확인 후 {'{날짜}'}까지 다시 안내드리겠습니다.</li>
      </ol>

      <div className="suggestion-actions">
        <button type="button" className="button button--primary">
          이 답장 사용
        </button>
        <button type="button" className="button">
          수정 후 사용
        </button>
        <button type="button" className="button">
          다른 답장(AI)
        </button>
        <button type="button" className="button button--danger">
          거절
        </button>
      </div>
    </aside>
  )
}

export default SuggestionCard
