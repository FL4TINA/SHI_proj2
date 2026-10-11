"""모델 로딩 상태(/readyz, /api/model)와 무중단 교체(/admin/reload)."""

import threading

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.model_manager import ModelManager
from app.verifier import MockVerifier

TOKEN = "test-admin-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def mock_client(settings) -> TestClient:
    return TestClient(create_app(settings.model_copy(update={"model_source": "mock", "model_admin_token": TOKEN})))


# ---------- /admin/reload ----------


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong"}, {"Authorization": TOKEN}])
def test_reload_needs_token(mock_client, headers):
    assert mock_client.post("/admin/reload", json={"version": "2"}, headers=headers).status_code == 401


def test_reload_is_off_without_token_setting(settings):
    client = TestClient(create_app(settings.model_copy(update={"model_source": "mock"})))  # 토큰 미설정
    assert client.post("/admin/reload", headers={"Authorization": "Bearer "}).status_code == 401


def test_reload_swaps_model(mock_client):
    response = mock_client.post("/admin/reload", json={"version": "12"}, headers=AUTH)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "reloaded"
    assert body["model_version"] == "12" and body["previous_version"] == "mock-1"
    assert body["load_seconds"] >= 0
    assert mock_client.get("/api/model").json()["model_version"] == "12"
    # 처리 이력에 남는다
    logs = mock_client.get("/api/logs", params={"type": "model_reload"}).json()
    assert logs and "mock-1 → 12" in logs[0]["message"]


def test_reload_without_body_loads_default(mock_client):
    mock_client.post("/admin/reload", json={"version": "12"}, headers=AUTH)
    body = mock_client.post("/admin/reload", headers=AUTH).json()
    assert body["model_version"] == "mock-1" and body["previous_version"] == "12"


def test_failed_reload_keeps_old_model(mock_client):
    def broken_loader(version):
        raise FileNotFoundError("meta.json 없음")

    mock_client.app.state.models._loader = broken_loader
    response = mock_client.post("/admin/reload", json={"version": "13"}, headers=AUTH)
    assert response.status_code == 422
    assert response.json() == {"status": "failed", "reason": "FileNotFoundError: meta.json 없음", "model_version": "mock-1"}
    # 기존 모델로 계속 서비스한다
    assert mock_client.get("/readyz").status_code == 200
    assert mock_client.get("/api/model").json()["model_version"] == "mock-1"


def test_reload_while_reloading_is_409(mock_client):
    models = mock_client.app.state.models
    started, finish = threading.Event(), threading.Event()

    def slow_loader(version):
        started.set()
        finish.wait(timeout=5)
        return MockVerifier(version=version)

    models._loader = slow_loader
    first = {}
    thread = threading.Thread(target=lambda: first.update(r=models.reload("20")))
    thread.start()
    assert started.wait(timeout=5)
    try:
        # 교체 중: 두 번째 교체는 409, 서비스는 기존 모델로 계속된다
        assert mock_client.post("/admin/reload", json={"version": "21"}, headers=AUTH).status_code == 409
        assert mock_client.get("/readyz").status_code == 200
        info = mock_client.get("/api/model").json()
        assert info["status"] == "reloading" and info["model_version"] == "mock-1"
    finally:
        finish.set()
        thread.join(timeout=5)
    assert first["r"].ok and models.verifier.model_version == "20"


# ---------- 처음 로딩 (/readyz 503) ----------


def test_readyz_is_503_while_loading(client):
    client.app.state.models = ModelManager(lambda version: MockVerifier())  # 아직 load_initial 전
    response = client.get("/readyz")
    assert response.status_code == 503
    assert response.json() == {"status": "not ready", "reason": "모델 로딩 중"}
    assert client.get("/api/model").json()["status"] == "loading"


def test_messages_are_503_while_loading(client):
    conversation_id = client.post("/api/conversations", json={"category": "식품"}).json()["conversation_id"]
    client.app.state.models = ModelManager(lambda version: MockVerifier())
    response = client.post(f"/api/conversations/{conversation_id}/messages", json={"text": "배송 언제 와요?", "category": "식품"})
    assert response.status_code == 503


def test_local_source_without_bundle_is_not_ready(settings):
    # 전달 폴더(MODEL_VERSION)를 정하지 않아 처음 로딩이 실패한다. 서버는 켜진 채 /readyz가 이유와 함께 503
    app = create_app(settings.model_copy(update={"model_source": "local", "model_version": ""}))
    client = TestClient(app)
    models = app.state.models
    for thread in threading.enumerate():
        if thread.name == "model-initial-load":
            thread.join(timeout=5)
    assert models.error and "MODEL_VERSION" in models.error
    response = client.get("/readyz")
    assert response.status_code == 503 and "모델 로딩 실패" in response.json()["reason"]
    assert client.get("/api/model").json()["status"] == "failed"


def test_unknown_model_source_fails_at_start(settings):
    with pytest.raises(ValueError):
        create_app(settings.model_copy(update={"model_source": "mlfow"}))
