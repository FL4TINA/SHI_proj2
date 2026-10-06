import { useState } from 'react'
import './App.css'
import CategorySelect from './components/CategorySelect.jsx'
import ChatPanel from './components/ChatPanel.jsx'
import SuggestionCard from './components/SuggestionCard.jsx'

// 업종 목록 (백엔드 GET /api/categories와 같은 목업). F3 이후 API에서 받아오도록 바꿀 수 있다.
const CATEGORIES = [
  '음식점', '카페·디저트', '베이커리', '꽃집', '의류·잡화', '미용·네일', '반려동물',
  '가구·인테리어', '학원·과외', '사진·스튜디오', '공예·핸드메이드', '숙박·펜션', '운동·필라테스', '수리·세탁',
]

// 처음 화면에 보일 예시 대화. F3에서 실제 대화로 바뀐다.
const INITIAL_MESSAGES = [
  { id: 'sample-1', role: 'customer', text: '안녕하세요, 꽃다발 주문하면 언제 받을 수 있나요?' },
  { id: 'sample-2', role: 'owner', text: '안녕하세요! 주문 확인 후 바로 안내드리겠습니다.' },
  { id: 'sample-3', role: 'customer', text: '내일 오후까지 받을 수 있을까요?' },
]

// 여러 컴포넌트가 함께 쓰는 상태(업종, 대화 목록)는 공통 부모인 App이 가진다.
function App() {
  const [category, setCategory] = useState('꽃집')
  const [messages, setMessages] = useState(INITIAL_MESSAGES)

  function handleSend(text) {
    // 기존 배열을 고치지 않고, 새 메시지를 붙인 "새 배열"로 바꾼다
    setMessages((previous) => [...previous, { id: crypto.randomUUID(), role: 'customer', text }])
  }

  return (
    <div className="app">
      <header className="app-header">
        <h1 className="app-title">사장님 답장 도우미</h1>
        <CategorySelect categories={CATEGORIES} value={category} onChange={setCategory} />
      </header>

      <main className="workspace">
        <ChatPanel messages={messages} onSend={handleSend} />
        <SuggestionCard category={category} />
      </main>
    </div>
  )
}

export default App
