import './App.css'

// F1: 레이아웃만 만든다. 대화와 추천 답장은 고정된 예시이고, 버튼은 아직 동작하지 않는다.
function App() {
  return (
    <div className="app">
      <header className="app-header">
        <h1 className="app-title">사장님 답장 도우미</h1>
        <label className="category-select">
          <span className="category-label">업종</span>
          <select defaultValue="꽃집">
            <option>음식점</option>
            <option>카페·디저트</option>
            <option>베이커리</option>
            <option>꽃집</option>
            <option>의류·잡화</option>
            <option>미용·네일</option>
            <option>반려동물</option>
          </select>
        </label>
      </header>

      <main className="workspace">
        {/* 왼쪽: 대화 내역 + 입력창 */}
        <section className="chat-panel" aria-label="대화 내역">
          <h2 className="panel-title">대화 내역</h2>

          <ul className="message-list">
            <li className="message message--customer">
              <span className="message-role">고객</span>
              <p className="message-bubble">안녕하세요, 꽃다발 주문하면 언제 받을 수 있나요?</p>
            </li>
            <li className="message message--owner">
              <span className="message-role">사장님</span>
              <p className="message-bubble">안녕하세요! 주문 확인 후 바로 안내드리겠습니다.</p>
            </li>
            <li className="message message--customer">
              <span className="message-role">고객</span>
              <p className="message-bubble">내일 오후까지 받을 수 있을까요?</p>
            </li>
          </ul>

          <div className="composer">
            <input className="composer-input" type="text" placeholder="고객 메시지를 입력하세요" />
            <button type="button" className="button button--primary">
              전송
            </button>
          </div>
        </section>

        {/* 오른쪽: 답장 추천 카드 */}
        <aside className="suggestion-card" aria-label="답장 추천">
          <div className="suggestion-header">
            <h2 className="panel-title">답장 추천</h2>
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
            <li className="suggestion">
              배송 가능 시간 확인 후 {'{날짜}'}까지 다시 안내드리겠습니다.
            </li>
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
      </main>
    </div>
  )
}

export default App
