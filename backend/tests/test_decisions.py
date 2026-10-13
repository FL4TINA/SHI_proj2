"""판정 기록, 피드백, 다시 생성, 통계 API 테스트."""

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.verifier import VerifyResult


def _start(client, category="꽃집") -> int:
    return client.post("/api/conversations", json={"category": category, "auto_reply": False}).json()["conversation_id"]


def _send(client, conversation_id, text, category="꽃집") -> dict:
    response = client.post(f"/api/conversations/{conversation_id}/messages", json={"text": text, "category": category})
    assert response.status_code == 200
    return response.json()


def _store(client):
    return client.app.state.store


def test_message_gets_decision_id(client):
    conversation_id = _start(client)
    first = _send(client, conversation_id, "꽃다발 언제 받을 수 있나요?")
    second = _send(client, conversation_id, "포장도 가능한가요?")
    assert isinstance(first["decision_id"], int)
    assert second["decision_id"] == first["decision_id"] + 1


def test_feedback_adds_owner_reply_to_history(client):
    conversation_id = _start(client)
    decision = _send(client, conversation_id, "꽃다발 언제 받을 수 있나요?")
    response = client.post(
        f"/api/decisions/{decision['decision_id']}/feedback",
        json={"action": "llm", "final_text": "내일 오후 6시에 받아보실 수 있습니다."},
    )
    assert response.status_code == 200
    assert response.json()["action"] == "llm"
    assert _store(client).recent_messages(conversation_id)[-1] == {
        "role": "owner", "text": "내일 오후 6시에 받아보실 수 있습니다.",
    }


def test_reject_does_not_add_owner_reply(client):
    conversation_id = _start(client)
    decision = _send(client, conversation_id, "꽃다발 언제 받을 수 있나요?")
    response = client.post(f"/api/decisions/{decision['decision_id']}/feedback", json={"action": "reject"})
    assert response.status_code == 200
    assert [m["role"] for m in _store(client).recent_messages(conversation_id)] == ["customer"]


def test_feedback_twice_is_409(client):
    decision = _send(client, _start(client), "꽃다발 언제 받을 수 있나요?")
    url = f"/api/decisions/{decision['decision_id']}/feedback"
    assert client.post(url, json={"action": "reject"}).status_code == 200
    assert client.post(url, json={"action": "reject"}).status_code == 409


@pytest.mark.parametrize("body", [
    {"action": "llm"},  # 답장 사용인데 final_text 없음
    {"action": "edited", "final_text": "   "},
    {"action": "template_1", "final_text": "캐시 답장"},  # AI 답장 판정에 캐시 답장 선택
    {"action": "unknown", "final_text": "x"},
])
def test_invalid_feedback_is_422(client, body):
    decision = _send(client, _start(client), "꽃다발 언제 받을 수 있나요?")
    assert client.post(f"/api/decisions/{decision['decision_id']}/feedback", json=body).status_code == 422


def test_unknown_decision_is_404(client):
    assert client.post("/api/decisions/999/feedback", json={"action": "reject"}).status_code == 404
    assert client.post("/api/decisions/999/regenerate").status_code == 404


def test_regenerate_makes_new_decision_without_new_customer_message(client):
    conversation_id = _start(client)
    original = _send(client, conversation_id, "꽃다발 언제 받을 수 있나요?")
    response = client.post(f"/api/decisions/{original['decision_id']}/regenerate")
    assert response.status_code == 200
    regenerated = response.json()
    assert regenerated["decision_id"] != original["decision_id"]
    assert regenerated["source"] == "llm"
    assert len(_store(client).recent_messages(conversation_id)) == 1  # 고객 메시지는 다시 추가되지 않음

    listed = client.get("/api/decisions").json()
    assert listed[0]["decision_id"] == regenerated["decision_id"]  # 최근 것부터
    assert listed[0]["regenerated_from"] == original["decision_id"]


def test_decisions_list_shows_feedback(client):
    decision = _send(client, _start(client), "꽃다발 언제 받을 수 있나요?")
    client.post(f"/api/decisions/{decision['decision_id']}/feedback", json={"action": "reject"})
    listed = client.get("/api/decisions?limit=5").json()
    assert listed[0]["feedback"] == "reject"
    assert listed[0]["text"] == "꽃다발 언제 받을 수 있나요?"


def test_stats(client):
    conversation_id = _start(client)
    first = _send(client, conversation_id, "꽃다발 언제 받을 수 있나요?")
    _send(client, conversation_id, "네")  # 문맥 필터에 걸림
    client.post(f"/api/decisions/{first['decision_id']}/regenerate")

    stats = client.get("/api/stats").json()
    assert stats["messages"] == 2
    assert stats["llm_calls"] == 3  # 메시지 2 + 다시 생성 1
    assert stats["regenerations"] == 1
    assert stats["skipped_by_filter"] == 1
    assert stats["cache_hits"] == 0
    assert stats["total_cost_krw"] > 0
    assert stats["avg_llm_cost_krw"] == pytest.approx(stats["total_cost_krw"] / 3, abs=1e-3)
    # 캐시 적중이 없으면 절감도 없다
    assert stats["estimated_savings_krw"] == 0 and stats["savings_rate"] == 0
    assert stats["estimated_cost_without_cache_krw"] == stats["total_cost_krw"]


def test_stats_without_llm_calls(client):
    stats = client.get("/api/stats").json()
    # LLM 호출이 없으면 평균 비용을 몰라 절감을 추정할 수 없다
    assert stats["avg_llm_cost_krw"] is None
    assert stats["savings_rate"] is None and stats["estimated_savings_krw"] is None
    assert stats["estimated_cost_without_cache_krw"] is None


# ---------- 캐시 적중 경로 (ML 모델 대신 항상 적중하는 가짜 Verifier) ----------

class AlwaysHitVerifier:
    name = "fake"
    model_version = "test-1"

    def recommend(self, text, category, threshold):
        return VerifyResult(
            hit=True,
            similarity=0.93,
            hit_prob=0.88,
            cluster={"id": 7, "intent": "배송_일정_문의", "rep_question": "언제 배송되나요?"},
            templates=[
                {"text": "{날짜}에 출고 예정입니다.", "slots": ["날짜"]},
                {"text": "주문하신 상품은 {날짜} 도착 예정입니다.", "slots": ["날짜"]},
            ],
        )


class CountingLLM:
    provider, model = "spy", "spy"

    def __init__(self, inner):
        self.inner, self.calls = inner, 0

    def generate(self, *args):
        self.calls += 1
        return self.inner.generate(*args)


@pytest.fixture
def cache_client(settings):
    app = create_app(settings)
    app.state.models.verifier = AlwaysHitVerifier()
    app.state.llm = CountingLLM(app.state.llm)
    return TestClient(app)


class DeliveryOnlyVerifier(AlwaysHitVerifier):
    """'배송'이 들어간 문의만 적중."""

    def recommend(self, text, category, threshold):
        return super().recommend(text, category, threshold) if "배송" in text else VerifyResult(hit=False)


def test_stats_estimates_savings(settings):
    app = create_app(settings)
    app.state.models.verifier = DeliveryOnlyVerifier()
    client = TestClient(app)
    conversation_id = _start(client)
    for text in ("언제 배송되나요?", "배송 조회 부탁해요", "환불 가능한가요?", "포장 되나요?"):
        _send(client, conversation_id, text)

    stats = client.get("/api/stats").json()
    assert (stats["messages"], stats["cache_hits"], stats["llm_calls"]) == (4, 2, 2)
    average = stats["total_cost_krw"] / 2
    # 캐시가 없었다면 적중 2건도 LLM 평균 비용만큼 들었을 것
    assert stats["estimated_savings_krw"] == pytest.approx(2 * average, abs=1e-3)
    assert stats["estimated_cost_without_cache_krw"] == pytest.approx(4 * average, abs=1e-3)
    assert stats["savings_rate"] == pytest.approx(0.5, abs=1e-3)


def test_cache_hit_skips_llm_and_costs_nothing(cache_client):
    body = _send(cache_client, _start(cache_client), "언제 배송되나요?")
    assert body["source"] == "cache"
    assert body["hit"] is True
    assert body["cost_krw"] == 0
    assert len(body["suggestions"]) == 2
    assert body["cluster"]["intent"] == "배송_일정_문의"
    assert cache_client.app.state.llm.calls == 0


def test_cache_template_feedback_and_regenerate(cache_client):
    conversation_id = _start(cache_client)
    body = _send(cache_client, conversation_id, "언제 배송되나요?")
    url = f"/api/decisions/{body['decision_id']}"

    # 다른 답장(AI): 캐시 적중이어도 LLM으로 다시 만든다. 캐시 답장 틀은 참고로 넘어간다
    regenerated = cache_client.post(f"{url}/regenerate").json()
    assert regenerated["source"] == "llm"
    assert cache_client.app.state.llm.calls == 1

    response = cache_client.post(f"{url}/feedback", json={"action": "template_2", "final_text": "주문하신 상품은 10월 8일 도착 예정입니다."})
    assert response.status_code == 200
    assert cache_client.post(f"/api/decisions/{regenerated['decision_id']}/feedback", json={"action": "template_3", "final_text": "x"}).status_code == 422

    stats = cache_client.get("/api/stats").json()
    assert stats["cache_hits"] == 1
    assert stats["messages"] == 1
    assert stats["llm_calls"] == 1
