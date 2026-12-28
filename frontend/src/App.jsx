import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import './App.css'
import {
  createConversation,
  getConversation,
  getExamples,
  listConversations,
  regenerate,
  sendFeedback,
  sendMessage,
  sendOwnerMessage,
  setAutoReply,
} from './api.js'
import CategorySelect from './components/CategorySelect.jsx'
import ChatPanel from './components/ChatPanel.jsx'
import CustomerList from './components/CustomerList.jsx'
import MobileViewSwitch from './components/MobileViewSwitch.jsx'
import SuggestionCard from './components/SuggestionCard.jsx'
import TabBar from './components/TabBar.jsx'
import { useOwnerEvents } from './useOwnerEvents.js'
// 채팅 외의 탭은 그 탭을 처음 열 때 불러온다 (화면별 나눠 불러오기).
// 특히 시뮬레이션의 그래프 라이브러리(Recharts)가 커서, 첫 화면(채팅)을 열 때는 받지 않게 한다.
const DashboardPage = lazy(() => import('./pages/DashboardPage.jsx'))
const LogPage = lazy(() => import('./pages/LogPage.jsx'))
const SettingsPage = lazy(() => import('./pages/SettingsPage.jsx'))
const SimulationPage = lazy(() => import('./pages/SimulationPage.jsx'))
import { useThreshold } from './threshold.js'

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

// 메시지 목록 합치기: 같은 메시지가 실시간 연결과 API 응답으로 두 번 와도 id로 한 번만 둔다
function mergeMessages(previous, incoming) {
  const byId = new Map(previous.map((m) => [m.id, m]))
  for (const m of incoming) byId.set(m.id, m)
  return [...byId.values()].sort((a, b) => a.id - b.id)
}

// 여러 컴포넌트가 함께 쓰는 상태는 공통 부모인 App이 가진다.
function App() {
  // 지금 보이는 화면. 라우터 없이 이 값 하나로 화면을 바꾼다
  const [tab, setTab] = useState('chat')
  // 기준값은 설정 화면과 함께 쓰는 전역 상태(Context)에서 읽는다. props로 받지 않는다
  const { threshold } = useThreshold()
  const [category, setCategory] = useState(DEFAULT_CATEGORY)
  const [examples, setExamples] = useState([]) // 지금 업종의 예시 문의 (채팅 화면 예시 버튼)
  const [conversations, setConversations] = useState([]) // 왼쪽 고객 목록
  const [listError, setListError] = useState(null)
  const [conversationId, setConversationId] = useState(null) // 지금 고른 고객(대화)
  const [messages, setMessages] = useState([]) // 고른 고객의 대화 내역
  const [result, setResult] = useState(null) // 고른 고객의 처리하지 않은 답장 추천
  // 무엇을 기다리는 중인지: 'send'(고객 메시지) | 'owner'(사장님 메시지) | 'regenerate'(다른 답장) | 'feedback'(버튼 기록) | null
  const [pending, setPending] = useState(null)
  const [error, setError] = useState(null)
  const [notice, setNotice] = useState(null) // 답장을 보냈거나 거절한 뒤 카드에 보여줄 안내
  const [typing, setTyping] = useState({}) // 대화별 "AI 답장 작성 중" ({대화 번호: true})
  // 휴대폰에서 채팅 탭의 어느 화면을 크게 보여줄지: 'customers' | 'chat' | 'suggestion' (넓은 화면에서는 쓰지 않는다)
  const [mobileView, setMobileView] = useState('chat')
  const listTimerRef = useRef(null)
  // 지금 고른 고객 (늦게 도착한 응답이 지금 고객의 것인지 확인할 때 쓴다)
  const currentIdRef = useRef(null)
  useEffect(() => {
    currentIdRef.current = conversationId
  }, [conversationId])

  // 화면이 처음 열릴 때 고객 목록을 불러와 가장 최근 고객을 고른다. 고객이 한 명도 없으면 한 명 만든다.
  // 개발 모드의 StrictMode는 이 effect를 일부러 두 번 실행하므로, 먼저 실행된 쪽의 결과는 ignore로 버린다.
  // (버리지 않으면 고객이 두 명 만들어진다)
  useEffect(() => {
    let ignore = false
    async function start() {
      try {
        let list = await listConversations()
        if (ignore) return
        if (list.length === 0) {
          await createConversation(DEFAULT_CATEGORY)
          list = await listConversations()
          if (ignore) return
        }
        setConversations(list)
        selectConversation(list[0].conversation_id)
      } catch (e) {
        if (!ignore) setListError(e.message)
      }
    }
    start()
    return () => {
      ignore = true
    }
  }, []) // 빈 배열 = 처음 한 번만

  // 업종이 바뀔 때마다 그 업종의 예시 문의를 불러온다. 예시는 없어도 되는 기능이라 실패하면 버튼만 숨긴다.
  // 예시는 백엔드가 지금 쓰는 판정기에 맞춰 준다 (실제 모델이면 그 모델의 예시, mock이면 임시 예시)
  useEffect(() => {
    let ignore = false
    getExamples(category)
      .then((rows) => {
        if (!ignore) setExamples(rows.map((row) => row.text))
      })
      .catch(() => {
        if (!ignore) setExamples([])
      })
    return () => {
      ignore = true
    }
  }, [category])

  // 고객을 고르면: 앞 고객의 화면을 비우고 id를 바꾼다. 불러오기는 아래 effect가 한다.
  // (화면 비우기는 "고르기"라는 사건의 일부라서 effect가 아니라 여기서 한다)
  function selectConversation(id) {
    setMobileView('chat') // 휴대폰: 고객을 고르면 그 고객의 대화 화면으로
    setMessages([])
    setResult(null)
    setError(null)
    setNotice(null)
    setConversationId(id)
  }

  // 고른 고객이 바뀔 때마다 그 고객의 대화 내역과 처리하지 않은 추천을 서버에서 불러온다.
  // 고객을 빠르게 바꾸면 앞 요청의 응답이 늦게 올 수 있으므로, 이미 다른 고객으로 바뀌었으면(ignore) 버린다.
  useEffect(() => {
    if (conversationId === null) return
    let ignore = false
    getConversation(conversationId)
      .then((data) => {
        if (ignore) return
        setMessages(data.messages)
        setResult(data.pending)
      })
      .catch((e) => {
        if (!ignore) setError(e.message)
      })
    return () => {
      ignore = true
    }
  }, [conversationId]) // conversationId가 바뀔 때마다 다시 실행

  // 고객 목록을 다시 불러온다 (마지막 메시지·답장 대기·순서가 바뀌므로)
  async function refreshConversations() {
    try {
      setConversations(await listConversations())
      setListError(null)
    } catch (e) {
      setListError(e.message)
    }
  }

  // 실시간 이벤트가 몰려 와도 목록은 0.3초에 한 번만 다시 불러온다
  function scheduleListRefresh() {
    clearTimeout(listTimerRef.current)
    listTimerRef.current = setTimeout(refreshConversations, 300)
  }

  // 지금 고객의 메시지를 서버에서 다시 받아 합친다 (실시간 연결이 끊겼을 때도 화면이 맞도록)
  async function reloadMessages(id, { withPending = false } = {}) {
    try {
      const data = await getConversation(id)
      // 기다리는 사이 다른 고객을 골랐으면 버린다 (앞 고객의 메시지가 지금 고객 화면에 섞이지 않게)
      if (currentIdRef.current !== id) return
      setMessages((previous) => mergeMessages(previous, data.messages))
      if (withPending) setResult(data.pending)
    } catch {
      // 다음 이벤트·고객 선택 때 다시 맞춰진다
    }
  }

  // 목록에서 지금 고른 고객 (이름·자동 답장 표시용). 상태를 따로 두지 않고 목록과 id로 계산한다
  const selectedCustomer = conversations.find((c) => c.conversation_id === conversationId)
  const autoReply = selectedCustomer?.auto_reply ?? true
  const waitingCount = conversations.filter((c) => c.waiting).length

  // 실시간 이벤트 처리 (useOwnerEvents.js). 고객 화면(/chat)에서 온 메시지도 여기로 바로 들어온다
  useOwnerEvents((type, data) => {
    const isCurrent = data.conversation_id === conversationId
    if (type === 'message') {
      if (isCurrent) setMessages((previous) => mergeMessages(previous, [data]))
      scheduleListRefresh()
    } else if (type === 'typing') {
      setTyping((previous) => ({ ...previous, [data.conversation_id]: data.active }))
    } else if (type === 'decision') {
      // 자동 답장이 꺼진 고객: 새 답장 추천을 카드에 띄운다 (켜진 고객은 AI가 바로 답하므로 카드가 없다)
      if (isCurrent && !autoReply && pending === null) reloadMessages(conversationId, { withPending: true })
    } else if (type === 'conversation') {
      scheduleListRefresh()
    } else if (type === 'reconnected' || type === 'poll') {
      // 다시 연결됐거나, 실시간이 막혀 직접 확인할 때(poll, 3초마다): 목록과 지금 대화를 다시 불러온다.
      // 버튼 처리 중(pending)에는 추천 카드를 건드리지 않는다
      refreshConversations()
      if (conversationId !== null) reloadMessages(conversationId, { withPending: !autoReply && pending === null })
    }
  })

  // "+ 새 고객": 대화를 하나 만들고 그 고객을 고른다
  async function handleCreateCustomer() {
    try {
      const data = await createConversation(category)
      await refreshConversations()
      selectConversation(data.conversation_id)
    } catch (e) {
      setListError(e.message)
    }
  }

  // 시연용 고객 메시지 입력 (실제 고객은 /chat 화면에서 보낸다)
  async function handleSendCustomer(text) {
    const id = conversationId
    setPending('send')
    setError(null)
    setNotice(null)
    try {
      const data = await sendMessage(id, { text, category, threshold })
      if (data.auto_reply) {
        setResult(null)
        setNotice('자동 답장을 보냈습니다.')
      } else {
        setResult(data)
      }
    } catch (e) {
      setResult(null)
      setError(e.message)
    } finally {
      setPending(null)
      setMobileView(autoReply ? 'chat' : 'suggestion') // 휴대폰: 자동 답장이면 대화, 아니면 추천 화면으로
      reloadMessages(id)
      refreshConversations()
    }
  }

  // 사장님 직접 메시지 (자동 답장이 켜져 있어도 언제든)
  async function handleSendOwner(text) {
    const id = conversationId
    setPending('owner')
    setError(null)
    try {
      const message = await sendOwnerMessage(id, text)
      setMessages((previous) => mergeMessages(previous, [message]))
      if (result) {
        // 직접 답했으니 남은 추천은 처리할 필요가 없다 (서버도 마지막 메시지가 사장님이면 추천을 보여주지 않는다)
        setResult(null)
        setNotice('직접 답장을 보냈습니다.')
      }
      refreshConversations()
    } catch (e) {
      setError(e.message)
    } finally {
      setPending(null)
    }
  }

  // "자동 답장" 스위치: 그 고객만 켜고 끈다. 목록을 먼저 바꿔 두고(바로 반응), 실패하면 되돌린다
  async function handleToggleAutoReply() {
    const id = conversationId
    const next = !autoReply
    const apply = (value) =>
      setConversations((previous) => previous.map((c) => (c.conversation_id === id ? { ...c, auto_reply: value } : c)))
    apply(next)
    try {
      await setAutoReply(id, next)
      if (!next) reloadMessages(id, { withPending: true }) // 끄면 남아 있던 추천이 있으면 카드에 보여준다
    } catch (e) {
      apply(!next)
      setError(e.message)
    }
  }

  // "이 답장 사용" / "수정 후 사용": 서버에 기록하면 사장님 메시지로 대화에 들어간다 (실시간 연결로도 온다)
  async function handleUse(text, action) {
    const id = conversationId
    setPending('feedback')
    setError(null)
    try {
      await sendFeedback(result.decision_id, { action, finalText: text })
      setResult(null)
      setNotice('답장을 보냈습니다. 다음 고객 메시지를 기다리는 중입니다.')
      setMobileView('chat') // 휴대폰: 보낸 답장이 보이는 대화 화면으로
      reloadMessages(id)
      refreshConversations()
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
      setNotice('추천을 거절했습니다. 고객은 아직 답장을 받지 못했습니다.')
      setMobileView('chat')
    } catch (e) {
      setError(e.message)
    } finally {
      setPending(null)
    }
  }

  return (
    <div className="app">
      <header className="app-header">
        <h1 className="app-title">TOCR management</h1>
        <TabBar tabs={TABS} value={tab} onChange={setTab} />
        {tab === 'chat' && <CategorySelect categories={CATEGORIES} value={category} onChange={setCategory} />}
      </header>

      {/* 조건부 렌더링: 지금 탭의 화면만 그린다. 다른 탭으로 가면 그 화면은 사라졌다가(언마운트) 돌아오면 새로 만들어진다 */}
      {tab === 'chat' && (
        // data-mobile-view: 휴대폰에서는 이 값의 화면 하나만 보인다 (App.css). 세 화면을 모두 그려 두고 CSS로 숨기므로
        // 화면을 바꿔도 입력하던 메시지나 고른 답장이 사라지지 않는다
        <main className="workspace" data-mobile-view={mobileView}>
          <MobileViewSwitch
            value={mobileView}
            onChange={setMobileView}
            waitingCount={waitingCount}
            hasSuggestion={result !== null}
            pending={pending === 'send' || pending === 'regenerate'}
          />
          <CustomerList
            conversations={conversations}
            selectedId={conversationId}
            onSelect={selectConversation}
            onCreate={handleCreateCustomer}
            disabled={pending !== null}
            error={listError}
          />
          <ChatPanel
            customerName={selectedCustomer?.customer_name}
            customerEmail={selectedCustomer?.customer_email}
            messages={messages}
            onSendCustomer={handleSendCustomer}
            onSendOwner={handleSendOwner}
            sending={pending !== null || conversationId === null}
            examples={examples}
            autoReply={autoReply}
            onToggleAutoReply={handleToggleAutoReply}
            typing={Boolean(typing[conversationId])}
          />
          <SuggestionCard
            category={category}
            result={result}
            pending={pending}
            error={error}
            notice={notice}
            autoReply={autoReply}
            onUse={handleUse}
            onRegenerate={handleRegenerate}
            onReject={handleReject}
          />
        </main>
      )}
      {/* 탭 화면 파일을 받는 동안 잠깐 보이는 안내 (한 번 받으면 다시 받지 않는다) */}
      <Suspense fallback={<p className="card-status page-loading">화면을 불러오는 중…</p>}>
        {tab === 'dashboard' && <DashboardPage />}
        {tab === 'logs' && <LogPage />}
        {tab === 'simulation' && <SimulationPage />}
        {tab === 'settings' && <SettingsPage />}
      </Suspense>
    </div>
  )
}

export default App
