import { useEffect, useRef, useState } from 'react'
import { OWNER_EVENTS_URL } from './api.js'
import { watchStream } from './streamWatch.js'

const EVENT_TYPES = ['message', 'typing', 'decision', 'conversation']

// 사장님 화면 실시간 연결 (SSE, GET /api/events). 모든 고객의 이벤트를 받는다.
// onEvent(종류, 내용): message(새 메시지) | typing({active}) | decision(새 답장 추천) | conversation({change})
//                     | reconnected(끊겼다가 다시 연결됨 → 놓친 것을 다시 불러오라는 뜻)
//                     | poll(실시간이 막혀 신호가 오지 않음 → 3초마다 불림, 목록·대화를 다시 불러오라는 뜻)
// 연결이 끊기면 EventSource가 알아서 다시 연결한다. 돌려주는 값: 지금 연결되어 있는지
export function useOwnerEvents(onEvent) {
  const [connected, setConnected] = useState(false)
  // 최신 처리 함수를 담아 둔다 (화면이 바뀔 때마다 연결을 다시 맺지 않게)
  const handlerRef = useRef(onEvent)
  useEffect(() => {
    handlerRef.current = onEvent
  }, [onEvent])

  useEffect(() => {
    const source = new EventSource(OWNER_EVENTS_URL)
    // 실시간이 막힌 곳(Cloudflare 임시 터널 등)에서는 3초마다 poll을 알린다 (streamWatch.js)
    const watch = watchStream(source, () => handlerRef.current?.('poll', {}))
    for (const type of EVENT_TYPES) {
      source.addEventListener(type, (event) => {
        watch.mark()
        handlerRef.current?.(type, JSON.parse(event.data))
      })
    }
    let openedBefore = false
    source.onopen = () => {
      setConnected(true)
      if (openedBefore) handlerRef.current?.('reconnected', {})
      openedBefore = true
    }
    source.onerror = () => setConnected(false)
    return () => {
      watch.stop()
      source.close()
    }
  }, [])

  return connected
}
