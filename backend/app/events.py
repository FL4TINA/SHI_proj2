"""실시간 이벤트 전달 (SSE, Server-Sent Events).

메시지가 저장되거나 판정이 만들어지면 저장소(store.py)가 EventHub.publish()를 부르고,
연결된 화면(고객 화면의 대화 하나, 사장님 화면 전체)에 바로 보낸다.

- 고객 구독(conversation_id 있음): 그 대화의 공개 이벤트만 (메시지, 작성 중)
- 사장님 구독(conversation_id 없음): 모든 대화의 모든 이벤트 (+ 판정 생성, 대화 생성·자동 답장 변경)

# TODO(배포 단계): 이벤트를 이 서버 프로세스 메모리 안에서만 전달한다. backend가 1개일 때만 정확하다.
# 여러 개로 늘리면 PostgreSQL LISTEN/NOTIFY 같은 공용 통로로 바꾼다 (CLAUDE.md 임시 구현 표).
"""

import asyncio
import json
import threading
from dataclasses import dataclass
from datetime import datetime

# 이 시간 동안 보낼 것이 없으면 ping 이벤트를 보낸다. 프록시가 조용한 연결을 끊지 않게 하고,
# 화면은 ping이 오는지로 실시간 연결이 살아 있는지 안다 (안 오면 주기적 확인으로 바꾼다).
# SSE 주석 줄(": ...")은 브라우저 EventSource가 화면에 알려 주지 않아서 이름 있는 이벤트로 보낸다.
# Cloudflare 임시 터널(trycloudflare)은 SSE를 지원하지 않아 이벤트를 모아 뒀다가 연결이 끝날 때 넘긴다 (2026-10-13 확인)
HEARTBEAT_SECONDS = 15
PING = "event: ping\ndata: {}\n\n"


@dataclass(eq=False)
class Subscriber:
    queue: asyncio.Queue
    loop: asyncio.AbstractEventLoop
    conversation_id: int | None  # None = 사장님(전부), 숫자 = 고객(그 대화의 공개 이벤트만)

    def wants(self, event: dict) -> bool:
        if self.conversation_id is None:
            return True
        return event["public"] and event["conversation_id"] == self.conversation_id


class EventHub:
    def __init__(self):
        self._subscribers: list[Subscriber] = []
        self._lock = threading.Lock()  # publish는 요청 처리 스레드(여러 개)에서, 구독은 이벤트 루프에서 부른다

    def subscribe(self, conversation_id: int | None = None) -> Subscriber:
        """이벤트 루프 안(async 함수)에서 부른다."""
        subscriber = Subscriber(asyncio.Queue(), asyncio.get_running_loop(), conversation_id)
        with self._lock:
            self._subscribers.append(subscriber)
        return subscriber

    def unsubscribe(self, subscriber: Subscriber) -> None:
        with self._lock:
            if subscriber in self._subscribers:
                self._subscribers.remove(subscriber)

    @property
    def subscriber_count(self) -> int:
        with self._lock:
            return len(self._subscribers)

    def publish(self, type: str, conversation_id: int | None, data: dict, *, public: bool = False) -> None:
        """어느 스레드에서 불러도 된다. public=True면 그 대화의 고객 화면에도 보낸다."""
        event = {"type": type, "conversation_id": conversation_id, "public": public, "data": data}
        with self._lock:
            targets = [s for s in self._subscribers if s.wants(event)]
        for subscriber in targets:
            try:
                # 큐는 구독한 이벤트 루프의 것이라, 다른 스레드에서는 그 루프에 넣어 달라고 부탁한다
                subscriber.loop.call_soon_threadsafe(subscriber.queue.put_nowait, event)
            except RuntimeError:  # 루프가 이미 닫힘 (연결이 끊긴 화면)
                self.unsubscribe(subscriber)


def _json_default(value):
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError(f"JSON으로 바꿀 수 없는 값: {type(value).__name__}")


def format_sse(event: dict) -> str:
    """SSE 한 건: "event: 종류" + "data: JSON" + 빈 줄. 화면은 EventSource.addEventListener(종류)로 받는다."""
    payload = {"conversation_id": event["conversation_id"], **event["data"]}
    return f"event: {event['type']}\ndata: {json.dumps(payload, ensure_ascii=False, default=_json_default)}\n\n"


async def event_stream(hub: EventHub, request, conversation_id: int | None = None):
    """StreamingResponse에 넘기는 비동기 생성기. 화면이 연결을 끊으면 구독을 지운다."""
    subscriber = hub.subscribe(conversation_id)
    try:
        yield PING  # 연결되자마자 보낸다: 프록시가 응답을 붙잡아 두지 않게, 화면이 "실시간 됨"을 바로 알게
        while not await request.is_disconnected():
            try:
                event = await asyncio.wait_for(subscriber.queue.get(), HEARTBEAT_SECONDS)
            except asyncio.TimeoutError:
                yield PING
                continue
            yield format_sse(event)
    finally:
        hub.unsubscribe(subscriber)


# StreamingResponse 헤더: 캐시하지 않고, nginx가 모아 두지 않고 바로 넘기게 (X-Accel-Buffering)
SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
