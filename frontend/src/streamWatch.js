// 실시간 연결(SSE)이 실제로 신호를 넘겨주는지 지켜보다가, 신호가 오지 않으면 주기적으로 poll()을 부른다.
//
// 서버는 연결하자마자, 그리고 보낼 것이 없어도 15초마다 ping 이벤트를 보낸다 (backend/app/events.py).
// Cloudflare 임시 터널(trycloudflare)처럼 SSE를 지원하지 않는 중간 서버는 신호를 모아 뒀다가 늦게 넘긴다.
// - 연결하고 5초 안에 첫 신호가 없으면 막혔다고 본다 (첫 ping은 연결 즉시 오므로)
// - 신호가 오다가 20초 넘게 끊기면 막혔다고 본다 (ping 간격 15초 + 여유)
// 막혔으면 3초마다 poll()로 새 메시지를 직접 확인하고, 신호가 다시 오면 저절로 멈춘다.
// 실시간이 되는 곳(localhost 등)에서는 poll이 불리지 않는다.

const FIRST_SIGNAL_MS = 5000
const STALE_MS = 20000
const POLL_MS = 3000

// source: EventSource, poll: 막혔을 때 부를 함수.
// 돌려주는 값: mark() = 신호를 받았다고 알림 (다른 이벤트 처리에서 부른다), stop() = 그만 지켜보기
export function watchStream(source, poll) {
  const startedAt = Date.now()
  let lastSignal = null // 아직 신호를 한 번도 못 받음
  const mark = () => {
    lastSignal = Date.now()
  }
  source.addEventListener('ping', mark)
  const timer = setInterval(() => {
    const now = Date.now()
    const blocked = lastSignal === null ? now - startedAt > FIRST_SIGNAL_MS : now - lastSignal > STALE_MS
    if (blocked) poll()
  }, POLL_MS)
  return { mark, stop: () => clearInterval(timer) }
}
