"""자동 답장 (대화별 켜기·끄기, 빈칸 채우기, 사장님 직접 메시지)."""

import pytest
from fastapi.testclient import TestClient

from app.main import CATEGORIES, create_app
from app.profiles import fill_all_slots
from app.prompts import SLOT_NAMES, find_slots
from app.verifier import VerifyResult


class HitOnDelivery:
    name, model_version = "fake", "test-1"

    def recommend(self, text, category, threshold):
        if "배송" in text:
            templates = [{"text": "{상품명}는 {날짜}에 {조직}로 발송됩니다.", "slots": ["상품명", "날짜", "조직"]}]
            return VerifyResult(hit=True, templates=templates, reason="accepted")
        return VerifyResult(hit=False, reason="below_threshold")


@pytest.fixture
def client(settings) -> TestClient:
    app = create_app(settings)
    app.state.models.verifier = HitOnDelivery()
    return TestClient(app)


def _start(client, **body) -> int:
    return client.post("/api/conversations", json={"category": "식품", **body}).json()["conversation_id"]


def _send(client, conversation_id, text) -> dict:
    response = client.post(f"/api/conversations/{conversation_id}/messages", json={"text": text, "category": "식품"})
    assert response.status_code == 200
    return response.json()


def _messages(client, conversation_id) -> list[tuple[str, str]]:
    return [(m["role"], m["text"]) for m in client.get(f"/api/conversations/{conversation_id}").json()["messages"]]


# ---------- 빈칸 채우기 ----------

def test_fill_all_slots_uses_shop_then_category_then_common_values():
    # 배송 이야기의 {조직}은 택배사, {시간}은 업종 값(출고 마감), 나머지는 공통 값. 조사도 받침에 맞춘다
    assert fill_all_slots("식품", "{상품명}는 {시간}까지 결제하면 {조직}로 발송됩니다.") == (
        "주문하신 상품은 오후 2시까지 결제하면 CJ대한통운으로 발송됩니다."
    )
    # 배송 이야기가 아니면 {조직}은 택배사가 아니다
    assert fill_all_slots("식품", "{조직}에서 나온 {상품명}입니다.") == "제조사에서 나온 주문하신 상품입니다."


@pytest.mark.parametrize("category", [*CATEGORIES, "꽃집"])
def test_fill_all_slots_leaves_no_blank(category):
    text = " ".join(f"{{{slot}}}" for slot in SLOT_NAMES)
    assert find_slots(fill_all_slots(category, text)) == []


# ---------- 자동 답장 ----------

def test_new_conversation_has_auto_reply_on(client):
    conversation_id = _start(client)
    assert client.get(f"/api/conversations/{conversation_id}").json()["auto_reply"] is True
    assert client.get("/api/conversations").json()[0]["auto_reply"] is True


def test_cache_hit_is_sent_automatically_without_blanks(client):
    conversation_id = _start(client)
    result = _send(client, conversation_id, "배송 언제 되나요?")
    assert result["source"] == "cache"
    assert result["auto_reply"]["text"] == "주문하신 상품은 내일 CJ대한통운으로 발송됩니다."
    assert _messages(client, conversation_id) == [
        ("customer", "배송 언제 되나요?"), ("bot", "주문하신 상품은 내일 CJ대한통운으로 발송됩니다."),
    ]
    # 처리한 추천이라 추천 카드에 남지 않고, 답장 대기도 아니다
    assert client.get(f"/api/conversations/{conversation_id}").json()["pending"] is None
    assert client.get("/api/conversations").json()[0]["waiting"] is False
    assert client.get("/api/decisions").json()[0]["feedback"] == "auto"


def test_llm_reply_is_sent_automatically(client):
    conversation_id = _start(client)
    result = _send(client, conversation_id, "환불 가능한가요?")
    assert result["source"] == "llm" and result["auto_reply"] is not None
    assert find_slots(result["auto_reply"]["text"]) == []
    assert _messages(client, conversation_id)[-1] == ("bot", result["auto_reply"]["text"])


def test_auto_reply_off_keeps_suggestion_for_owner(client):
    conversation_id = _start(client)
    response = client.patch(f"/api/conversations/{conversation_id}", json={"auto_reply": False})
    assert response.json() == {"conversation_id": conversation_id, "auto_reply": False}

    result = _send(client, conversation_id, "배송 언제 되나요?")
    assert result["auto_reply"] is None
    # 사장님 추천은 지금처럼 빈칸을 남긴다 (택배사만 채움)
    assert result["suggestions"][0]["text"] == "{상품명}는 {날짜}에 CJ대한통운으로 발송됩니다."
    detail = client.get(f"/api/conversations/{conversation_id}").json()
    assert detail["auto_reply"] is False and detail["pending"]["decision_id"] == result["decision_id"]
    assert _messages(client, conversation_id) == [("customer", "배송 언제 되나요?")]

    # 다시 켜면 다음 메시지부터 자동
    client.patch(f"/api/conversations/{conversation_id}", json={"auto_reply": True})
    assert _send(client, conversation_id, "배송 언제 되나요?")["auto_reply"] is not None


def test_auto_replied_decision_rejects_owner_feedback(client):
    conversation_id = _start(client)
    decision_id = _send(client, conversation_id, "배송 언제 되나요?")["decision_id"]
    response = client.post(f"/api/decisions/{decision_id}/feedback", json={"action": "reject"})
    assert response.status_code == 409


def test_toggle_is_logged(client):
    conversation_id = _start(client)
    client.patch(f"/api/conversations/{conversation_id}", json={"auto_reply": False})
    log = client.get("/api/logs", params={"type": "conversation"}).json()[0]
    assert log["message"].endswith("자동 답장 끔") and log["data"]["auto_reply"] is False


def test_patch_unknown_conversation_is_404(client):
    assert client.patch("/api/conversations/999", json={"auto_reply": False}).status_code == 404


# ---------- 사장님 직접 메시지 ----------

def test_owner_message_any_time(client):
    conversation_id = _start(client)
    _send(client, conversation_id, "배송 언제 되나요?")  # 자동 답장
    response = client.post(f"/api/conversations/{conversation_id}/owner-messages", json={"text": " 내일 오전에 출발해요. "})
    assert response.status_code == 200
    assert response.json()["role"] == "owner" and response.json()["text"] == "내일 오전에 출발해요."
    assert [role for role, _ in _messages(client, conversation_id)] == ["customer", "bot", "owner"]
    assert client.get("/api/logs", params={"type": "message"}).json()[0]["message"] == '사장님: "내일 오전에 출발해요."'


def test_owner_message_answers_waiting_customer(client):
    conversation_id = _start(client, auto_reply=False)
    _send(client, conversation_id, "환불 가능한가요?")
    client.post(f"/api/conversations/{conversation_id}/owner-messages", json={"text": "네, 가능합니다."})
    summary = client.get("/api/conversations").json()[0]
    assert summary["waiting"] is False and summary["last_message"]["role"] == "owner"
    # 직접 답했으니 남은 추천은 보여주지 않는다
    assert client.get(f"/api/conversations/{conversation_id}").json()["pending"] is None


@pytest.mark.parametrize("body, status", [({"text": "   "}, 422), ({"text": ""}, 422)])
def test_owner_message_must_have_text(client, body, status):
    conversation_id = _start(client)
    assert client.post(f"/api/conversations/{conversation_id}/owner-messages", json=body).status_code == status


def test_owner_message_unknown_conversation_is_404(client):
    assert client.post("/api/conversations/999/owner-messages", json={"text": "안녕하세요"}).status_code == 404
