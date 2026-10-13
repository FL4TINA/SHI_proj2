"""하루 LLM 비용 한도 (LLM_DAILY_BUDGET_KRW): 넘으면 LLM을 부르지 않고 기본 안내 답장."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.db import DecisionRow
from app.main import create_app
from app.pipeline import FALLBACK_REPLY
from app.verifier import VerifyResult


class CountingLLM:
    provider, model = "spy", "spy"

    def __init__(self, inner):
        self.inner, self.calls = inner, 0

    def generate(self, *args):
        self.calls += 1
        return self.inner.generate(*args)


class HitOnDelivery:
    name, model_version = "fake", "test-1"

    def recommend(self, text, category, threshold):
        if "배송" in text:
            return VerifyResult(hit=True, templates=[{"text": "{날짜}에 출고됩니다.", "slots": ["날짜"]}], reason="accepted")
        return VerifyResult(hit=False, reason="below_threshold")


def _client(settings, budget):
    app = create_app(settings.model_copy(update={"llm_daily_budget_krw": budget}))
    app.state.models.verifier = HitOnDelivery()
    app.state.llm = CountingLLM(app.state.llm)
    client = TestClient(app)
    conversation_id = client.post("/api/conversations", json={"category": "식품", "auto_reply": False}).json()["conversation_id"]

    def send(text):
        return client.post(f"/api/conversations/{conversation_id}/messages", json={"text": text, "category": "식품"}).json()

    return client, send


def test_under_budget_calls_llm(settings):
    client, send = _client(settings, budget=2000)
    body = send("환불 가능한가요?")
    assert body["source"] == "llm" and client.app.state.llm.calls == 1
    stats = client.get("/api/stats").json()
    assert stats["today_llm_cost_krw"] == pytest.approx(body["cost_krw"], abs=1e-3)
    assert stats["daily_budget_krw"] == 2000


def test_over_budget_gives_fallback_without_llm(settings):
    client, send = _client(settings, budget=0.01)  # MockLLM 한 번(약 0.6원)이면 넘는다
    first = send("환불 가능한가요?")
    assert first["source"] == "llm"

    second = send("교환 되나요?")
    assert second["source"] == "fallback" and second["reason"] == "llm_budget_exceeded"
    assert second["suggestions"] == [{"text": FALLBACK_REPLY, "slots": []}] and second["cost_krw"] == 0
    assert client.app.state.llm.calls == 1  # 두 번째는 LLM을 부르지 않았다

    # 캐시 적중은 한도와 상관없다
    assert send("배송 언제 되나요?")["source"] == "cache"

    # 다시 생성도 한도를 따른다
    regenerated = client.post(f"/api/decisions/{first['decision_id']}/regenerate").json()
    assert regenerated["source"] == "fallback" and client.app.state.llm.calls == 1

    # 기본 안내 답장도 "AI 답장 사용"으로 기록할 수 있다
    response = client.post(
        f"/api/decisions/{second['decision_id']}/feedback", json={"action": "llm", "final_text": FALLBACK_REPLY}
    )
    assert response.status_code == 200

    stats = client.get("/api/stats").json()
    assert stats["llm_calls"] == 1  # 기본 안내는 LLM 호출로 세지 않는다
    log = client.get("/api/logs", params={"type": "decision"}).json()
    assert any("기본 안내 답장" in e["message"] for e in log)


def test_zero_budget_means_no_limit(settings):
    client, send = _client(settings, budget=0)
    for text in ("환불 가능한가요?", "교환 되나요?", "취소할게요"):
        assert send(text)["source"] == "llm"
    assert client.app.state.llm.calls == 3


def test_yesterday_cost_does_not_count(settings):
    client, send = _client(settings, budget=1.0)
    store = client.app.state.store
    send("환불 가능한가요?")
    # 오늘 비용을 어제로 옮기면 오늘 합계는 0 → 다시 LLM을 부른다
    with store._begin() as s:
        for row in s.query(DecisionRow).all():
            row.cost_krw = 999.0
            row.created_at = datetime.now(timezone.utc) - timedelta(days=2)
    assert store.today_llm_cost() == 0
    assert send("교환 되나요?")["source"] == "llm"
