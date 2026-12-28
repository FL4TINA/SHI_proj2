"""요일 불일치 막기 (time_guard.py): 문의의 요일과 답장 틀의 시점 단어가 어긋나면 그 답장 틀을 쓰지 않는다."""

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.time_guard import drop_weekday_conflicts, weekday_conflict
from app.verifier import VerifyResult


@pytest.mark.parametrize(
    ("query", "template", "conflict"),
    [
        ("금요일 발송 가능한가요?", "주문하신 건은 금일 출고됩니다.", True),  # 금요일 ≠ 금일(오늘)
        ("금요일 발송 가능한가요?", "오늘 출고되어 내일 도착합니다.", True),
        ("금요일 발송 가능한가요?", "금요일에 출고됩니다.", False),  # 같은 요일
        ("금요일 발송 가능한가요?", "{날짜}에 출고됩니다.", False),  # 답장에 시점 단어가 없으면 사장님이 채운다
        ("오늘 금요일인데 발송되나요?", "금일 출고됩니다.", False),  # 문의에도 오늘이 있다
        ("금일 발송 가능한가요?", "주문하신 건은 금일 출고됩니다.", False),  # 문의에 요일이 없으면 검사하지 않는다
        ("어제 주문했는데 언제 배송될까요?", "오늘 출고되었습니다.", False),  # 상대 시점끼리는 막지 않는다
        ("화요일 날 받아볼 수 있겠죠?", "익일 도착 예정입니다.", True),
    ],
)
def test_weekday_conflict(query, template, conflict):
    assert weekday_conflict(query, template) is conflict


def test_drop_keeps_order():
    templates = [{"text": "금일 출고됩니다."}, {"text": "{날짜}에 출고됩니다."}, {"text": "금요일 출고됩니다."}]
    kept, dropped = drop_weekday_conflicts("금요일 발송되나요?", templates)
    assert [t["text"] for t in kept] == ["{날짜}에 출고됩니다.", "금요일 출고됩니다."]
    assert [t["text"] for t in dropped] == ["금일 출고됩니다."]


# ---------- 메시지 처리 흐름 ----------


class FixedVerifier:
    """항상 적중, 답장 틀은 주어진 것."""

    name, model_version = "fake", "test-1"

    def __init__(self, texts):
        self.texts = texts

    def recommend(self, text, category, threshold):
        return VerifyResult(
            hit=True, similarity=0.9, hit_prob=0.99, cluster={"id": 1, "intent": "배송", "rep_question": "언제 와요?"},
            templates=[{"text": t, "slots": []} for t in self.texts], policy="all",
        )


class SpyLLM:
    provider, model = "spy", "spy"

    def __init__(self, inner):
        self.inner, self.references = inner, None

    def generate(self, category, history, text, references):
        self.references = references
        return self.inner.generate(category, history, text, references)


def _client(settings, texts):
    app = create_app(settings)
    app.state.models.verifier = FixedVerifier(texts)
    app.state.llm = SpyLLM(app.state.llm)
    return TestClient(app)


def _send(client, text):
    conversation_id = client.post("/api/conversations", json={"category": "식품"}).json()["conversation_id"]
    return client.post(f"/api/conversations/{conversation_id}/messages", json={"text": text, "category": "식품"}).json()


def test_one_conflicting_template_is_dropped(settings):
    client = _client(settings, ["주문하신 건은 금일 출고됩니다.", "{날짜}에 출고 예정입니다."])
    body = _send(client, "금요일 발송 가능한가요?")
    assert body["source"] == "cache" and body["hit"] is True
    assert [s["text"] for s in body["suggestions"]] == ["{날짜}에 출고 예정입니다."]


def test_all_conflicting_goes_to_llm_without_them(settings):
    client = _client(settings, ["주문하신 건은 금일 출고됩니다.", "오늘 바로 보내드립니다."])
    body = _send(client, "금요일 발송 가능한가요?")
    assert body["source"] == "llm" and body["hit"] is False
    assert client.app.state.llm.references == []  # 어긋난 답장은 LLM 참고로도 넘기지 않는다
    log = client.get("/api/logs", params={"type": "decision"}).json()[0]
    assert "요일이 답장 틀과 맞지 않아" in log["message"] and log["data"]["time_conflicts"] == 2


def test_no_weekday_keeps_cache(settings):
    client = _client(settings, ["주문하신 건은 금일 출고됩니다."])
    body = _send(client, "금일 발송 가능한가요?")
    assert body["source"] == "cache"
