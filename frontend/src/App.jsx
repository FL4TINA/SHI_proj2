import { useEffect, useState } from 'react'
import './App.css'
import { createConversation, sendMessage } from './api.js'
import CategorySelect from './components/CategorySelect.jsx'
import ChatPanel from './components/ChatPanel.jsx'
import SuggestionCard from './components/SuggestionCard.jsx'

// 업종 목록 (백엔드 GET /api/categories와 같은 목업)
const CATEGORIES = [
  '음식점', '카페·디저트', '베이커리', '꽃집', '의류·잡화', '미용·네일', '반려동물',
  '가구·인테리어', '학원·과외', '사진·스튜디오', '공예·핸드메이드', '숙박·펜션', '운동·필라테스', '수리·세탁',
]

// 여러 컴포넌트가 함께 쓰는 상태는 공통 부모인 App이 가진다.
function App() {
  const [category, setCategory] = useState('꽃집')
  const [messages, setMessages] = useState([])
  const [conversationId, setConversationId] = useState(null)
  const [result, setResult] = useState(null) // 마지막 답장 추천 응답
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)

  // 화면이 처음 열릴 때 한 번 대화를 만든다.
  // 개발 모드의 StrictMode는 이 effect를 일부러 두 번 실행하므로, 먼저 실행된 쪽의 결과는 ignore로 버린다.
  useEffect(() => {
    let ignore = false
    createConversation(category)
      .then((data) => {
        if (!ignore) setConversationId(data.conversation_id)
      })
      .catch((e) => {
        if (!ignore) setError(e.message)
      })
    return () => {
      ignore = true
    }
    // 빈 배열 = 처음 한 번만 실행. 업종은 메시지마다 함께 보내므로 바뀌어도 대화를 다시 만들지 않는다.
  }, [])

  async function handleSend(text) {
    setMessages((previous) => [...previous, { id: crypto.randomUUID(), role: 'customer', text }])
    setLoading(true)
    setError(null)
    try {
      // 처음에 대화 만들기가 실패했다면(백엔드가 늦게 켜진 경우 등) 여기서 다시 만든다
      const id = conversationId ?? (await createConversation(category)).conversation_id
      setConversationId(id)
      const data = await sendMessage(id, { text, category })
      setResult(data)
    } catch (e) {
      setResult(null)
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="app">
      <header className="app-header">
        <h1 className="app-title">사장님 답장 도우미</h1>
        <CategorySelect categories={CATEGORIES} value={category} onChange={setCategory} />
      </header>

      <main className="workspace">
        <ChatPanel messages={messages} onSend={handleSend} sending={loading} />
        <SuggestionCard category={category} result={result} loading={loading} error={error} />
      </main>
    </div>
  )
}

export default App
