import pytest
from sqlalchemy import text

from app.db import SchemaMismatchError, init_db, make_engine


def _new_conversation(client) -> int:
    response = client.post("/api/conversations", json={"category": "꽃집"})
    assert response.status_code == 200
    return response.json()["conversation_id"]


def test_message_returns_llm_draft(client):
    conversation_id = _new_conversation(client)
    response = client.post(
        f"/api/conversations/{conversation_id}/messages",
        json={"text": "꽃다발 주문하면 언제 받을 수 있나요?", "category": "꽃집"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["hit"] is False
    assert body["source"] == "llm"
    assert body["llm_model"] == "mock"
    assert len(body["suggestions"]) == 1
    assert body["suggestions"][0]["slots"] == ["날짜"]
    assert body["cost_krw"] > 0
    assert body["threshold"] == 0.8175606002894978  # 요청에 없으면 기본값 (ML validation 선정값, 반올림 안 함)


def test_threshold_from_request(client):
    conversation_id = _new_conversation(client)
    body = client.post(
        f"/api/conversations/{conversation_id}/messages",
        json={"text": "포장 가능한가요?", "category": "꽃집", "threshold": 0.8},
    ).json()
    assert body["threshold"] == 0.8


def test_short_reply_skips_cache(client):
    conversation_id = _new_conversation(client)
    body = client.post(f"/api/conversations/{conversation_id}/messages", json={"text": "네", "category": "꽃집"}).json()
    assert body["skipped_by_filter"] is True
    assert body["source"] == "llm"


def test_unknown_conversation_is_404(client):
    response = client.post("/api/conversations/999/messages", json={"text": "안녕하세요", "category": "꽃집"})
    assert response.status_code == 404


def test_invalid_threshold_is_422(client):
    conversation_id = _new_conversation(client)
    response = client.post(
        f"/api/conversations/{conversation_id}/messages", json={"text": "안녕하세요", "category": "꽃집", "threshold": 1.5}
    )
    assert response.status_code == 422


def test_model_info_reports_mock(client):
    body = client.get("/api/model").json()
    assert body.pop("loaded_at")  # 로딩 시각 (ISO 문자열)
    assert body == {
        "status": "ready", "verifier": "none", "model_name": None, "model_version": None, "bundle_version": None,
        "embedding_revision": None, "core_version": None, "default_threshold": 0.8175606002894978,
        "llm_provider": "mock", "llm_model": "mock",
    }


def test_categories_and_health(client):
    assert len(client.get("/api/categories").json()) == 14
    assert client.get("/healthz").json() == {"status": "ok"}
    assert client.get("/readyz").status_code == 200


def test_server_stops_when_db_column_is_missing():
    """DB 변경 SQL을 빠뜨리면(예: decisions.reason) 서버가 알아보기 쉬운 오류로 시작을 멈춘다."""
    engine = make_engine("sqlite+pysqlite:///:memory:")
    init_db(engine)
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE decisions DROP COLUMN reason"))
    with pytest.raises(SchemaMismatchError, match="decisions.reason"):
        init_db(engine)


def test_readyz_is_503_when_db_is_down(client):
    # 아무것도 열려 있지 않은 포트로 연결을 바꿔서 DB가 꺼진 상황을 만든다
    client.app.state.engine = make_engine("postgresql+psycopg://semcache:x@127.0.0.1:1/semcache")
    response = client.get("/readyz")
    assert response.status_code == 503
    assert response.json()["status"] == "not ready"
