import { useEffect, useState } from 'react'
import './App.css'
import { createConversation, regenerate, sendFeedback, sendMessage } from './api.js'
import CategorySelect from './components/CategorySelect.jsx'
import ChatPanel from './components/ChatPanel.jsx'
import SuggestionCard from './components/SuggestionCard.jsx'
import TabBar from './components/TabBar.jsx'
import DashboardPage from './pages/DashboardPage.jsx'
import LogPage from './pages/LogPage.jsx'
import PlaceholderPage from './pages/PlaceholderPage.jsx'

const TABS = [
  { id: 'chat', label: '채팅 응대' },
  { id: 'dashboard', label: '대시보드' },
  { id: 'logs', label: '로그' },
  { id: 'simulation', label: '시뮬레이션' },
  { id: 'settings', label: '설정' },
]

// 업종 14개 (AI-Hub 데이터의 category 값과 같아야 한다. 백엔드 GET /api/categories와 같은 목록)
const CATEGORIES = [
  '가구인테리어', '건강', '기타', '디지털가전', '병원', '뷰티', '생활잡화',
  '슈퍼', '식품', '음식점', '의류', '출산육아', '카페', '패션',
]
const DEFAULT_CATEGORY = '식품' // 처음 선택된 업종

// 캐시 판정 시연용 대조 예시 (ML 모델 연결 후: 앞은 캐시 적중, 뒤는 AI 생성이 나와야 한다)
const EXAMPLES = ['금일 출고되나요?', '금요일 출고되나요?']

// 여러 컴포넌트가 함께 쓰는 상태는 공통 부모인 App이 가진다.
function App() {
  // 지금 보이는 화면. 라우터 없이 이 값 하나로 화면을 바꾼다
  const [tab, setTab] = useState('chat')
  const [category, setCategory] = useState(DEFAULT_CATEGORY)
  const [messages, setMessages] = useState([])
  const [conversationId, setConversationId] = useState(null)
  const [result, setResult] = useState(null) // 마지막 답장 추천 응답
  // 무엇을 기다리는 중인지: 'send'(메시지) | 'regenerate'(다른 답장) | 'feedback'(버튼 기록) | null
  const [pending, setPending] = useState(null)
  const [error, setError] = useState(null)
  const [notice, setNotice] = useState(null) // 답장을 보냈거나 거절한 뒤 카드에 보여줄 안내

  // 화면이 처음 열릴 때 한 번 대화를 만든다.
  // 개발 모드의 StrictMode는 이 effect를 일부러 두 번 실행하므로, 먼저 실행된 쪽의 결과는 ignore로 버린다.
  useEffect(() => {
    let ignore = false
    createConversation(DEFAULT_CATEGORY)
      .then((data) => {
        if (!ignore) setConversationId(data.conversation_id)
      })
      .catch((e) => {
        if (!ignore) setError(e.message)
      })
    return () => {
      ignore = true
    }
    // 빈 배열 = 처음 한 번만 실행. 업종은 메시지마다 함께 보내므로, 대화는 처음 업종으로 한 번만 만든다.
  }, [])

  async function handleSend(text) {
    setMessages((previous) => [...previous, { id: crypto.randomUUID(), role: 'customer', text }])
    setPending('send')
    setError(null)
    setNotice(null)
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
      setPending(null)
    }
  }

  // "이 답장 사용" / "수정 후 사용": 서버에 기록한 뒤 사장님 말풍선으로 대화에 넣는다
  async function handleUse(text, action) {
    setPending('feedback')
    setError(null)
    try {
      await sendFeedback(result.decision_id, { action, finalText: text })
      setMessages((previous) => [...previous, { id: crypto.randomUUID(), role: 'owner', text }])
      setResult(null)
      setNotice('답장을 보냈습니다. 다음 고객 메시지를 기다리는 중입니다.')
    } catch (e) {
      setError(e.message) // 추천은 그대로 두고 에러만 보여준다
    } finally {
      setPending(null)
    }
  }

  // "다른 답장(AI)": 같은 고객 메시지로 새 AI 답장을 받아 카드를 바꾼다
  async function handleRegenerate() {
    const decisionId = result.decision_id
    setPending('regenerate')
    setError(null)
    try {
      setResult(await regenerate(decisionId))
    } catch (e) {
      setError(e.message)
    } finally {
      setPending(null)
    }
  }

  // "거절": 기록만 하고 카드를 비운다
  async function handleReject() {
    setPending('feedback')
    setError(null)
    try {
      await sendFeedback(result.decision_id, { action: 'reject' })
      setResult(null)
      setNotice('추천을 거절했습니다.')
    } catch (e) {
      setError(e.message)
    } finally {
      setPending(null)
    }
  }

  return (
    <div className="app">
      <header className="app-header">
        <h1 className="app-title">사장님 답장 도우미</h1>
        <TabBar tabs={TABS} value={tab} onChange={setTab} />
        {tab === 'chat' && <CategorySelect categories={CATEGORIES} value={category} onChange={setCategory} />}
      </header>

      {/* 조건부 렌더링: 지금 탭의 화면만 그린다. 다른 탭으로 가면 그 화면은 사라졌다가(언마운트) 돌아오면 새로 만들어진다 */}
      {tab === 'chat' && (
        <main className="workspace">
          <ChatPanel messages={messages} onSend={handleSend} sending={pending !== null} examples={EXAMPLES} />
          <SuggestionCard
            category={category}
            result={result}
            pending={pending}
            error={error}
            notice={notice}
            onUse={handleUse}
            onRegenerate={handleRegenerate}
            onReject={handleReject}
          />
        </main>
      )}
      {tab === 'dashboard' && <DashboardPage />}
      {tab === 'logs' && <LogPage />}
      {tab === 'simulation' && (
        <PlaceholderPage title="시뮬레이션">
          기준값(threshold)을 바꿨을 때 캐시 적중률·정확도가 어떻게 달라지는지 그래프로 보여줄 화면입니다.
          <br />
          ML 팀원의 시뮬레이션 데이터가 준비되면 F6에서 만듭니다.
        </PlaceholderPage>
      )}
      {tab === 'settings' && (
        <PlaceholderPage title="설정">
          캐시 판정 기준값(threshold)을 정하는 화면입니다. F6에서 만듭니다.
          <br />
          지금은 백엔드 .env의 DEFAULT_THRESHOLD(0.76)를 씁니다.
        </PlaceholderPage>
      )}
    </div>
  )
}

export default App
