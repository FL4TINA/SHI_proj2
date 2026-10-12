"""판정 이유 (pipeline.decide_reason, 응답·판정 목록의 reason)."""

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.pipeline import REASONS
from app.verifier import LocalVerifier, VerifyResult


class ScriptedVerifier:
    """정해 둔 결과를 그대로 돌려준다."""

    name, model_version = "fake", "test-1"

    def __init__(self, result):
        self.result = result

    def recommend(self, text, category, threshold):
        return self.result


TEMPLATE = [{"text": "{날짜}에 출고됩니다.", "slots": ["날짜"]}]


def _client(settings, verifier=None, source="none"):
    app = create_app(settings.model_copy(update={"model_source": source}))
    if verifier is not None:
        app.state.models.verifier = verifier
    return TestClient(app)


def _send(client, text, category="식품"):
    conversation_id = client.post("/api/conversations", json={"category": category}).json()["conversation_id"]
    return client.post(f"/api/conversations/{conversation_id}/messages", json={"text": text, "category": category}).json()


@pytest.mark.parametrize(
    ("result", "text", "reason", "source"),
    [
        (VerifyResult(hit=True, templates=TEMPLATE, reason="accepted"), "언제 와요?", "accepted", "cache"),
        (VerifyResult(hit=False, templates=TEMPLATE, reason="below_threshold"), "언제 와요?", "below_threshold", "llm"),
        (VerifyResult(hit=False, templates=TEMPLATE, reason="ambiguous_intent"), "언제 와요?", "ambiguous_intent", "llm"),
        (VerifyResult(hit=False, reason="too_short"), "언제 와요?", "too_short", "llm"),
        (VerifyResult(hit=True, templates=[], reason="accepted"), "언제 와요?", "no_template", "llm"),  # 적중인데 답장 틀 없음
        (VerifyResult(hit=True, templates=[{"text": "금일 출고됩니다.", "slots": []}], reason="accepted"),
         "금요일 발송되나요?", "weekday_conflict", "llm"),  # 서비스 규칙이 모델 판정보다 우선
        (VerifyResult(hit=False), "언제 와요?", "below_threshold", "llm"),  # 이유가 없는 판정기
        (VerifyResult(hit=True, templates=TEMPLATE), "네", "context_filter", "llm"),  # 문맥 필터는 판정 전에 걸린다
    ],
)
def test_reason_in_response(settings, result, text, reason, source):
    body = _send(_client(settings, ScriptedVerifier(result)), text)
    assert body["reason"] == reason and body["source"] == source
    assert reason in REASONS


def test_no_cache_verifier(settings):
    assert _send(_client(settings), "언제 와요?")["reason"] == "no_cache"


def test_mock_verifier_reasons(settings):
    client = _client(settings, source="mock")
    assert _send(client, "금일 출고되나요?")["reason"] == "accepted"  # mock_examples.csv의 hit 예시
    assert _send(client, "금요일 출고되나요?")["reason"] == "below_threshold"


def test_unknown_category_on_real_model(settings):
    class Engine:  # 업종 확인에서 멈추므로 recommend는 부르지 않는다
        rule = {"verifier": 0.88}
        meta = {}
        categories = ("식품",)
        folder = "/nonexistent"

    client = _client(settings, LocalVerifier(Engine(), "v1"))
    assert _send(client, "언제 와요?", category="꽃집")["reason"] == "unknown_category"


def test_regenerate_and_list(settings):
    client = _client(settings, ScriptedVerifier(VerifyResult(hit=False, reason="ambiguous_intent")))
    body = _send(client, "언제 와요?")
    regenerated = client.post(f"/api/decisions/{body['decision_id']}/regenerate").json()
    assert regenerated["reason"] == "regenerated"
    reasons = [d["reason"] for d in client.get("/api/decisions").json()]
    assert reasons == ["regenerated", "ambiguous_intent"]
    log = client.get("/api/logs", params={"type": "decision"}).json()[0]
    assert "다른 뜻의 캐시와 점수 차이가 작음" in log["message"] and log["data"]["reason"] == "ambiguous_intent"
