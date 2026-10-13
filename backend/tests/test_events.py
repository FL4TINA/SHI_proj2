"""실시간 이벤트 전달 (events.py)과 저장소의 이벤트 발행."""

import asyncio
import json
import threading

import pytest
from fastapi.testclient import TestClient

from app.events import EventHub, format_sse
from app.main import create_app


async def _receive(subscriber, timeout=1.0):
    return await asyncio.wait_for(subscriber.queue.get(), timeout)


def test_customer_gets_only_public_events_of_own_conversation():
    async def scenario():
        hub = EventHub()
        owner = hub.subscribe()
        customer = hub.subscribe(conversation_id=1)
        hub.publish("message", 1, {"text": "안녕하세요"}, public=True)
        hub.publish("decision", 1, {"decision_id": 7})  # 사장님만
        hub.publish("message", 2, {"text": "다른 대화"}, public=True)  # 사장님만

        assert [(await _receive(owner))["type"] for _ in range(3)] == ["message", "decision", "message"]
        assert (await _receive(customer))["data"] == {"text": "안녕하세요"}
        assert customer.queue.empty()

    asyncio.run(scenario())


def test_publish_from_other_thread_reaches_subscriber():
    # 요청 처리는 스레드에서, 실시간 연결은 이벤트 루프에서 돈다
    async def scenario():
        hub = EventHub()
        subscriber = hub.subscribe()
        thread = threading.Thread(target=hub.publish, args=("typing", 3, {"active": True}), kwargs={"public": True})
        thread.start()
        thread.join()
        assert (await _receive(subscriber))["data"] == {"active": True}

    asyncio.run(scenario())


def test_unsubscribe_stops_delivery():
    async def scenario():
        hub = EventHub()
        subscriber = hub.subscribe()
        hub.unsubscribe(subscriber)
        hub.publish("message", 1, {}, public=True)
        assert hub.subscriber_count == 0 and subscriber.queue.empty()

    asyncio.run(scenario())


def test_format_sse():
    from datetime import datetime, timezone

    event = {"type": "message", "conversation_id": 4, "public": True,
             "data": {"text": "배송 언제", "created_at": datetime(2026, 10, 13, tzinfo=timezone.utc)}}
    text = format_sse(event)
    assert text.startswith("event: message\ndata: ") and text.endswith("\n\n")
    assert json.loads(text.split("data: ", 1)[1]) == {
        "conversation_id": 4, "text": "배송 언제", "created_at": "2026-10-13T00:00:00+00:00",
    }


# ---------- 저장소가 무엇을 언제 알리는지 ----------

class Recorder:
    def __init__(self):
        self.events = []

    def publish(self, type, conversation_id, data, *, public=False):
        self.events.append((type, data.get("role") or data.get("change") or data.get("active"), public))


@pytest.fixture
def recorded(settings):
    app = create_app(settings)
    recorder = Recorder()
    app.state.store.hub = recorder
    return TestClient(app), recorder


def test_auto_reply_flow_events(recorded):
    client, recorder = recorded
    conversation_id = client.post("/api/conversations", json={"category": "식품"}).json()["conversation_id"]
    client.post(f"/api/conversations/{conversation_id}/messages", json={"text": "환불 가능한가요?", "category": "식품"})
    assert recorder.events == [
        ("conversation", "created", False),
        ("typing", True, True),
        ("message", "customer", True),
        ("decision", None, False),
        ("message", "bot", True),
        ("typing", False, True),
    ]


def test_manual_flow_has_no_typing_and_owner_reply_is_public(recorded):
    client, recorder = recorded
    conversation_id = client.post("/api/conversations", json={"category": "식품", "auto_reply": False}).json()["conversation_id"]
    decision = client.post(
        f"/api/conversations/{conversation_id}/messages", json={"text": "환불 가능한가요?", "category": "식품"}
    ).json()
    client.post(f"/api/decisions/{decision['decision_id']}/feedback", json={"action": "llm", "final_text": "네, 가능합니다."})
    client.patch(f"/api/conversations/{conversation_id}", json={"auto_reply": True})
    assert recorder.events == [
        ("conversation", "created", False),
        ("message", "customer", True),
        ("decision", None, False),
        ("message", "owner", True),  # 추천 카드로 보낸 답장도 고객 화면에 간다
        ("conversation", "auto_reply", False),
    ]
