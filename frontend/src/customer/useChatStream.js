import { useCallback, useEffect, useRef, useState } from 'react'
import { watchStream } from '../streamWatch.js'
import { chatStreamUrl, getChatMessages } from './customerApi.js'

// 대화 하나의 메시지를 실시간으로 받는다 (SSE).
// - 처음에 지금까지의 메시지를 불러오고, 실시간 연결(EventSource)로 새 메시지·"작성 중" 신호를 받는다.
// - 연결이 끊기면 EventSource가 알아서 다시 연결한다. 다시 연결되면(onopen) 놓친 메시지를 after=로 받아 채운다.
// - 같은 메시지가 두 번 와도(실시간 + 보내기 응답) id로 합쳐서 한 번만 보인다.
// - 받은 내용은 대화 번호와 함께 둔다. 대화가 바뀌면 이전 대화의 내용은 보이지 않는다 (effect에서 비우지 않아도 된다).
// onExpired: 토큰이 맞지 않거나 대화가 없을 때(서버를 다시 켜서 비밀 키가 바뀐 경우 등) 부른다
// 돌려주는 addMessages(대화 번호, 메시지 목록): 보내기 응답처럼 실시간 연결 밖에서 받은 메시지를 넣는다
export function useChatStream(chat, onExpired) {
  const chatId = chat?.conversationId ?? null
  const [data, setData] = useState({ chatId: null, messages: [], typing: false })
  const lastIdRef = useRef(0)
  // 최신 onExpired를 담아 둔다 (함수가 바뀔 때마다 실시간 연결을 다시 맺지 않게)
  const expiredRef = useRef(onExpired)
  useEffect(() => {
    expiredRef.current = onExpired
  }, [onExpired])

  // 그 대화의 내용만 바꾼다. 다른 대화의 내용이 들어 있으면 비우고 시작한다
  const update = useCallback((id, change) => {
    setData((previous) => change(previous.chatId === id ? previous : { chatId: id, messages: [], typing: false }))
  }, [])

  const addMessages = useCallback(
    (id, list) => {
      if (!list.length) return
      lastIdRef.current = Math.max(lastIdRef.current, ...list.map((m) => m.id))
      update(id, (previous) => {
        const byId = new Map(previous.messages.map((m) => [m.id, m]))
        for (const m of list) byId.set(m.id, m)
        return {
          ...previous,
          messages: [...byId.values()].sort((a, b) => a.id - b.id),
          // 가게 답장이 왔으면 "작성 중"을 끈다 (끄는 신호보다 메시지가 먼저 온다)
          typing: list.some((m) => m.role !== 'customer') ? false : previous.typing,
        }
      })
    },
    [update],
  )

  useEffect(() => {
    if (!chat) return
    let ignore = false
    lastIdRef.current = 0

    function fetchMissed() {
      getChatMessages(chat, lastIdRef.current)
        .then((list) => {
          if (!ignore) addMessages(chat.conversationId, list)
        })
        .catch((e) => {
          if (!ignore && (e.status === 401 || e.status === 404)) expiredRef.current?.()
        })
    }

    fetchMissed()
    const source = new EventSource(chatStreamUrl(chat))
    // 실시간이 막힌 곳(Cloudflare 임시 터널 등)에서는 3초마다 놓친 메시지를 직접 받는다 (streamWatch.js)
    const watch = watchStream(source, fetchMissed)
    source.addEventListener('message', (event) => {
      watch.mark()
      addMessages(chat.conversationId, [JSON.parse(event.data)])
    })
    source.addEventListener('typing', (event) => {
      watch.mark()
      const { active } = JSON.parse(event.data)
      update(chat.conversationId, (previous) => ({ ...previous, typing: active }))
    })
    source.onopen = fetchMissed // 다시 연결되면 끊긴 동안 놓친 메시지를 받는다

    return () => {
      ignore = true
      watch.stop()
      source.close()
    }
  }, [chat, addMessages, update])

  const current = data.chatId === chatId
  return { messages: current ? data.messages : [], typing: current && data.typing, addMessages }
}
