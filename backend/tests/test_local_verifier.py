"""실제 판정기(MODEL_SOURCE=local). 변환 규칙은 가짜 엔진으로 확인하고 (ML 라이브러리 없이 실행),
실제 전달 폴더로 하는 확인은 RUN_MODEL_TESTS=1일 때만 한다 (로딩 약 10초, backend/README.md "실제 모델")."""

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.verifier import LocalVerifier, load_local_verifier

MODEL_THRESHOLD = 0.8311920762062073


class FakeEngine:
    """semcache_core.Engine.recommend()와 같은 모양의 결과를 돌려준다."""

    threshold = MODEL_THRESHOLD
    metadata = {"model_version": "run-abc", "embedding_revision": "5617a9f6", "core_version": "0.3.1"}

    def __init__(self, hit=True, templates=("{날짜}에 출고됩니다.", "보통 {숫자}일 걸립니다.")):
        self.hit, self.templates, self.calls = hit, list(templates), []

    def recommend(self, text, category, threshold=None):
        self.calls.append((text, category, threshold))
        return {
            "hit": self.hit, "similarity": 0.93, "hit_prob": 0.91 if self.hit else 0.4, "policy": "all",
            "templates": self.templates,  # 패키지는 미적중이어도 후보 답장을 준다
            "cluster": {"id": 7, "model_version": "run-abc", "intent": "배송_일정", "category": "식품", "rep_question": "언제 와요?"},
        }


def test_converts_engine_result():
    engine = FakeEngine()
    verifier = LocalVerifier(engine, "v1")
    result = verifier.recommend("배송 언제 와요?", "식품", 0.85)
    assert engine.calls == [("배송 언제 와요?", "식품", 0.85)]  # 요청 기준값을 그대로 넘긴다
    assert result.hit is True and result.policy == "all"
    assert result.similarity == 0.93 and result.hit_prob == 0.91
    assert result.cluster == {"id": 7, "intent": "배송_일정", "rep_question": "언제 와요?"}
    assert result.templates == [
        {"text": "{날짜}에 출고됩니다.", "slots": ["날짜"]},
        {"text": "보통 {숫자}일 걸립니다.", "slots": ["숫자"]},
    ]


def test_reports_bundle_info():
    verifier = LocalVerifier(FakeEngine(), "v1")
    assert (verifier.name, verifier.model_name, verifier.model_version) == ("local", "shi-semantic-cache", "v1")
    assert (verifier.bundle_version, verifier.embedding_revision, verifier.core_version) == ("run-abc", "5617a9f6", "0.3.1")
    assert verifier.default_threshold == MODEL_THRESHOLD


@pytest.mark.parametrize("version", ["", "../secret", "a/b", ".hidden"])
def test_rejects_bad_version(settings, version):
    with pytest.raises(ValueError):
        load_local_verifier(settings.model_copy(update={"model_dir": "/tmp"}), version or None)


def test_missing_folder(settings, tmp_path):
    with pytest.raises(FileNotFoundError):
        load_local_verifier(settings.model_copy(update={"model_dir": str(tmp_path)}), "run-x")


def test_model_threshold_becomes_default(client):
    """실제 모델이 있으면 기본 기준값은 .env 값이 아니라 모델의 thresholds.json 값이다."""
    client.app.state.models.verifier = LocalVerifier(FakeEngine(hit=False), "v1")
    assert client.get("/api/model").json()["default_threshold"] == MODEL_THRESHOLD
    assert client.get("/api/simulation").json()["default_threshold"] == MODEL_THRESHOLD
    conversation_id = client.post("/api/conversations", json={"category": "식품"}).json()["conversation_id"]
    body = client.post(
        f"/api/conversations/{conversation_id}/messages", json={"text": "배송 언제 와요?", "category": "식품"}
    ).json()
    assert body["threshold"] == MODEL_THRESHOLD and body["source"] == "llm"


# ---------- 실제 전달 폴더 (선택) ----------

MODEL_DIR = os.environ.get("TEST_MODEL_DIR", "/workspace/ml-pipeline/data/10_delivery")
MODEL_VERSION = os.environ.get("TEST_MODEL_VERSION", "run-2ac7f095481043bbb4556f868cdc3c58")
HF_HOME = os.environ.get("TEST_HF_HOME", "/workspace/ml-pipeline/data/06_models/huggingface")
real_model = pytest.mark.skipif(
    os.environ.get("RUN_MODEL_TESTS") != "1" or not (Path(MODEL_DIR) / MODEL_VERSION).is_dir(),
    reason="실제 모델 확인은 RUN_MODEL_TESTS=1과 전달 폴더가 있을 때만",
)


@real_model
def test_real_bundle_end_to_end(settings):
    app = create_app(settings.model_copy(update={
        "model_source": "local", "model_dir": MODEL_DIR, "model_version": MODEL_VERSION, "hf_home": HF_HOME,
    }))
    for thread in __import__("threading").enumerate():
        if thread.name == "model-initial-load":
            thread.join(timeout=300)
    client = TestClient(app)
    assert client.get("/readyz").status_code == 200, client.get("/readyz").json()
    info = client.get("/api/model").json()
    assert info["verifier"] == "local" and info["model_version"] == MODEL_VERSION
    assert info["default_threshold"] == MODEL_THRESHOLD
    conversation_id = client.post("/api/conversations", json={"category": "의류"}).json()["conversation_id"]
    body = client.post(
        f"/api/conversations/{conversation_id}/messages", json={"text": "사이즈 교환 가능한가요?", "category": "의류"}
    ).json()
    assert body["source"] == "cache" and body["hit"] is True and body["cost_krw"] == 0
    assert 1 <= len(body["suggestions"]) <= 2
