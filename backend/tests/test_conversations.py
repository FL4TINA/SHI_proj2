"""고객 목록(GET /api/conversations)과 대화 하나 조회(GET /api/conversations/{id}) 테스트."""


def _start(client, **body) -> dict:
    response = client.post("/api/conversations", json={"category": "식품", "auto_reply": False, **body})
    assert response.status_code == 200
    return response.json()


def _send(client, conversation_id, text) -> dict:
    response = client.post(f"/api/conversations/{conversation_id}/messages", json={"text": text, "category": "식품"})
    assert response.status_code == 200
    return response.json()


def _feedback(client, decision_id, action, final_text=None) -> None:
    response = client.post(f"/api/decisions/{decision_id}/feedback", json={"action": action, "final_text": final_text})
    assert response.status_code == 200


def _list(client) -> list[dict]:
    response = client.get("/api/conversations")
    assert response.status_code == 200
    return response.json()


def _detail(client, conversation_id) -> dict:
    response = client.get(f"/api/conversations/{conversation_id}")
    assert response.status_code == 200
    return response.json()


def test_customer_name_is_automatic_or_given(client):
    first = _start(client)
    assert first["customer_name"] == f"고객 {first['conversation_id']}"
    named = _start(client, customer_name="  김민지  ")
    assert named["customer_name"] == "김민지"


def test_empty_list(client):
    assert _list(client) == []


def test_list_is_newest_activity_first(client):
    older = _start(client)["conversation_id"]
    newer = _start(client)["conversation_id"]
    assert [c["conversation_id"] for c in _list(client)] == [newer, older]

    # 먼저 만든 대화에 메시지가 오면 맨 위로 올라온다
    _send(client, older, "빵 언제 도착하나요?")
    conversations = _list(client)
    assert [c["conversation_id"] for c in conversations] == [older, newer]
    assert conversations[0]["last_message"]["text"] == "빵 언제 도착하나요?"
    assert conversations[1]["last_message"] is None


def test_waiting_until_owner_replies(client):
    conversation_id = _start(client)["conversation_id"]
    assert _list(client)[0]["waiting"] is False  # 메시지 없음

    decision = _send(client, conversation_id, "빵 언제 도착하나요?")
    assert _list(client)[0]["waiting"] is True  # 고객 메시지에 아직 답장 안 함

    _feedback(client, decision["decision_id"], "llm", "내일 도착합니다.")
    summary = _list(client)[0]
    assert summary["waiting"] is False
    assert summary["last_message"]["role"] == "owner"


def test_detail_has_messages_and_pending_suggestion(client):
    conversation_id = _start(client)["conversation_id"]
    first = _send(client, conversation_id, "빵 언제 도착하나요?")
    _feedback(client, first["decision_id"], "llm", "내일 도착합니다.")
    second = _send(client, conversation_id, "포장도 되나요?")

    detail = _detail(client, conversation_id)
    assert [(m["role"], m["text"]) for m in detail["messages"]] == [
        ("customer", "빵 언제 도착하나요?"),
        ("owner", "내일 도착합니다."),
        ("customer", "포장도 되나요?"),
    ]
    assert detail["pending"]["decision_id"] == second["decision_id"]
    assert detail["pending"]["suggestions"] == second["suggestions"]


def test_pending_follows_regenerate(client):
    conversation_id = _start(client)["conversation_id"]
    original = _send(client, conversation_id, "빵 언제 도착하나요?")
    regenerated = client.post(f"/api/decisions/{original['decision_id']}/regenerate").json()
    assert _detail(client, conversation_id)["pending"]["decision_id"] == regenerated["decision_id"]


def test_no_pending_after_feedback(client):
    conversation_id = _start(client)["conversation_id"]
    used = _send(client, conversation_id, "빵 언제 도착하나요?")
    _feedback(client, used["decision_id"], "llm", "내일 도착합니다.")
    assert _detail(client, conversation_id)["pending"] is None

    rejected = _send(client, conversation_id, "포장도 되나요?")
    _feedback(client, rejected["decision_id"], "reject")
    assert _detail(client, conversation_id)["pending"] is None
    assert _list(client)[0]["waiting"] is True  # 거절해도 고객은 아직 답장을 못 받았다


def test_detail_not_found(client):
    assert client.get("/api/conversations/999").status_code == 404
