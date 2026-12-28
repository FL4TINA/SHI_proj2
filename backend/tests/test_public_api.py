"""고객 화면 API (/api/public/...)."""

import pytest
from fastapi.testclient import TestClient

from app.main import CATEGORIES, create_app
from app.prompts import find_slots
from app.public import make_token
from app.verifier import VerifyResult


class HitOnDelivery:
    name, model_version = "fake", "test-1"

    def recommend(self, text, category, threshold):
        if "배송" in text:
            return VerifyResult(hit=True, templates=[{"text": "{날짜}에 발송됩니다.", "slots": ["날짜"]}], reason="accepted")
        return VerifyResult(hit=False, reason="below_threshold")


@pytest.fixture
def client(settings) -> TestClient:
    app = create_app(settings.model_copy(update={"public_token_secret": "test-secret"}))
    app.state.models.verifier = HitOnDelivery()
    return TestClient(app)


def _start(client, category="식품", **body) -> dict:
    response = client.post("/api/public/conversations", json={"category": category, **body})
    assert response.status_code == 200
    return response.json()


def _send(client, chat, text, token=None):
    return client.post(
        f"/api/public/conversations/{chat['conversation_id']}/messages",
        json={"text": text},
        headers={"X-Chat-Token": token if token is not None else chat["token"]},
    )


def test_shops_are_demo_shops_only(client):
    # 고객 화면에는 메뉴 표가 있는 시연 가게 5곳만 (업종 14개는 백엔드·사장님 화면에 그대로)
    shops = client.get("/api/public/shops").json()
    assert [s["name"] for s in shops] == ["A식당", "C카페", "E식품", "G옷가게", "J전자"]
    assert shops[0]["category"] == "음식점" and shops[0]["business_hours"]
    assert all(len(s["suggestions"]) == 4 for s in shops)  # 가게를 고르면 보이는 추천 질문
    assert shops[0]["suggestions"][0] == "여기서 어떤 메뉴 인기가 많아요?"
    assert len(CATEGORIES) == 14


def test_non_demo_shop_cannot_start(client):
    assert client.post("/api/public/conversations", json={"category": "가구인테리어"}).status_code == 422


def test_start_conversation_gives_token_and_shop(client):
    chat = _start(client, customer_name="민수")
    assert chat["token"] == make_token("test-secret", chat["conversation_id"])
    assert chat["shop"]["name"] == "E식품"
    # 사장님 화면 고객 목록에 나타나고, 자동 답장이 켜져 있다
    summary = client.get("/api/conversations").json()[0]
    assert summary["customer_name"] == "민수" and summary["auto_reply"] is True


def test_unknown_shop_is_422(client):
    assert client.post("/api/public/conversations", json={"category": "꽃집"}).status_code == 422


def test_send_gets_auto_reply_without_judgment_details(client):
    chat = _start(client)
    response = _send(client, chat, "배송 언제 되나요?")
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"message", "reply"}
    assert body["message"]["role"] == "customer" and body["message"]["text"] == "배송 언제 되나요?"
    assert body["reply"]["role"] == "bot" and body["reply"]["text"] == "내일 발송됩니다."
    assert set(body["reply"]) == {"id", "role", "text", "created_at"}  # 적중 확률·비용 등은 없다


def test_llm_reply_has_no_blank(client):
    chat = _start(client)
    reply = _send(client, chat, "환불 가능한가요?").json()["reply"]
    assert reply is not None and find_slots(reply["text"]) == []


def test_auto_reply_off_waits_for_owner(client):
    chat = _start(client)
    client.patch(f"/api/conversations/{chat['conversation_id']}", json={"auto_reply": False})
    assert _send(client, chat, "환불 가능한가요?").json()["reply"] is None
    # 사장님 직접 답장이 고객 메시지 목록에 보인다
    client.post(f"/api/conversations/{chat['conversation_id']}/owner-messages", json={"text": "네, 가능합니다."})
    messages = client.get(
        f"/api/public/conversations/{chat['conversation_id']}/messages", headers={"X-Chat-Token": chat["token"]}
    ).json()
    assert [(m["role"], m["text"]) for m in messages] == [("customer", "환불 가능한가요?"), ("owner", "네, 가능합니다.")]


def test_messages_after(client):
    chat = _start(client)
    first = _send(client, chat, "배송 언제 되나요?").json()
    url = f"/api/public/conversations/{chat['conversation_id']}/messages"
    after = client.get(url, params={"after": first["message"]["id"], "token": chat["token"]}).json()
    assert [m["id"] for m in after] == [first["reply"]["id"]]


@pytest.mark.parametrize("token", ["", "wrong"])
def test_bad_token_is_401(client, token):
    chat = _start(client)
    assert _send(client, chat, "배송 언제 되나요?", token=token).status_code == 401
    url = f"/api/public/conversations/{chat['conversation_id']}"
    assert client.get(f"{url}/messages", params={"token": token}).status_code == 401
    assert client.get(f"{url}/stream", params={"token": token}).status_code == 401


def test_token_of_other_conversation_is_401(client):
    mine, other = _start(client), _start(client)
    assert _send(client, other, "배송 언제 되나요?", token=mine["token"]).status_code == 401


def test_blank_message_is_422(client):
    chat = _start(client)
    assert _send(client, chat, "   ").status_code == 422
