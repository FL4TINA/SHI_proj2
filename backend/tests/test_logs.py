"""처리 이력 로그(GET /api/logs) 테스트."""

import pytest
from fastapi.testclient import TestClient

from app.llm import LLMError
from app.main import create_app
from tests.test_decisions import AlwaysHitVerifier


def _start(client) -> int:
    return client.post("/api/conversations", json={"category": "식품", "auto_reply": False}).json()["conversation_id"]


def _send(client, conversation_id, text) -> dict:
    return client.post(f"/api/conversations/{conversation_id}/messages", json={"text": text, "category": "식품"}).json()


def _logs(client, **params) -> list[dict]:
    response = client.get("/api/logs", params=params)
    assert response.status_code == 200
    return response.json()


def test_message_flow_is_logged_newest_first(client):
    conversation_id = _start(client)
    decision = _send(client, conversation_id, "빵 언제 도착하나요?")

    logs = _logs(client)
    assert [e["type"] for e in logs] == ["llm_call", "decision", "message", "conversation"]
    assert logs[3]["message"] == f"대화 {conversation_id} 생성 · 고객 {conversation_id} · 식품"
    assert logs[2]["message"] == '고객: "빵 언제 도착하나요?" (식품)'
    assert "캐시 미적중" in logs[1]["message"] and "AI 생성" in logs[1]["message"]
    assert logs[0]["decision_id"] == decision["decision_id"]
    assert logs[0]["data"]["input_tokens"] == decision["input_tokens"]
    assert logs[0]["data"]["cost_krw"] == decision["cost_krw"]


def test_feedback_and_regenerate_are_logged(client):
    conversation_id = _start(client)
    original = _send(client, conversation_id, "빵 언제 도착하나요?")
    regenerated = client.post(f"/api/decisions/{original['decision_id']}/regenerate").json()
    client.post(
        f"/api/decisions/{regenerated['decision_id']}/feedback",
        json={"action": "edited", "final_text": "내일 오전에 도착합니다."},
    )

    logs = _logs(client, limit=3)
    assert [e["type"] for e in logs] == ["feedback", "llm_call", "regenerate"]
    assert logs[0]["message"] == '수정 후 사용 · "내일 오전에 도착합니다."'
    assert logs[0]["data"]["action"] == "edited"
    assert logs[2]["data"]["regenerated_from"] == original["decision_id"]


def test_reject_is_logged_without_text(client):
    decision = _send(client, _start(client), "빵 언제 도착하나요?")
    client.post(f"/api/decisions/{decision['decision_id']}/feedback", json={"action": "reject"})
    assert _logs(client, limit=1)[0]["message"] == "거절"


def test_context_filter_is_logged(client):
    _send(client, _start(client), "네")
    decision_log = _logs(client, type="decision")[0]
    assert "문맥 필터" in decision_log["message"]
    assert decision_log["data"]["skipped_by_filter"] is True


def test_type_filter_and_limit(client):
    conversation_id = _start(client)
    for text in ["빵 언제 도착하나요?", "포장 되나요?", "교환 가능한가요?"]:
        _send(client, conversation_id, text)
    llm_logs = _logs(client, type="llm_call")
    assert len(llm_logs) == 3 and {e["type"] for e in llm_logs} == {"llm_call"}
    assert len(_logs(client, limit=2)) == 2
    assert client.get("/api/logs", params={"type": "unknown"}).status_code == 422


class FailingLLM:
    provider, model = "fail", "fail"

    def generate(self, *args):
        raise LLMError("LLM 호출 실패: APITimeoutError")


def test_llm_error_is_logged(settings):
    app = create_app(settings)
    app.state.llm = FailingLLM()
    client = TestClient(app)
    conversation_id = _start(client)
    response = client.post(f"/api/conversations/{conversation_id}/messages", json={"text": "빵 언제 와요?", "category": "식품"})
    assert response.status_code == 502

    error = _logs(client, type="error")[0]
    assert error["message"] == "답장 생성 실패: LLM 호출 실패: APITimeoutError"
    assert error["conversation_id"] == conversation_id


def test_cache_hit_logs_no_llm_call(settings):
    app = create_app(settings)
    app.state.models.verifier = AlwaysHitVerifier()
    client = TestClient(app)
    _send(client, _start(client), "언제 배송되나요?")

    types = [e["type"] for e in _logs(client)]
    assert "llm_call" not in types
    assert "캐시 적중" in _logs(client, type="decision")[0]["message"]


def test_data_survives_restart(settings, tmp_path):
    """서버를 다시 켜도(앱을 새로 만들어도) 대화·판정·로그가 DB에 남아 있다."""
    db_settings = settings.model_copy(update={"database_url": f"sqlite+pysqlite:///{tmp_path / 'restart.db'}"})
    first = TestClient(create_app(db_settings))
    conversation_id = _start(first)
    decision = _send(first, conversation_id, "빵 언제 도착하나요?")

    second = TestClient(create_app(db_settings))  # 재시작
    assert _send(second, conversation_id, "포장도 되나요?")["decision_id"] == decision["decision_id"] + 1
    assert second.get("/api/stats").json()["messages"] == 2
    assert [e["type"] for e in _logs(second, type="conversation")] == ["conversation"]


@pytest.mark.parametrize("bad_limit", [0, 1001])
def test_limit_range(client, bad_limit):
    assert client.get("/api/logs", params={"limit": bad_limit}).status_code == 422
