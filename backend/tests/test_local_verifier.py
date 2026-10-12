"""실제 판정기(MODEL_SOURCE=local, semcache_core 1.0.0). 변환 규칙은 가짜 엔진으로 확인하고 (ML 라이브러리 없이 실행),
실제 전달 폴더로 하는 확인은 RUN_MODEL_TESTS=1일 때만 한다 (로딩·샘플 검증 약 20초, backend/README.md "실제 모델")."""

import json
import os
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.verifier import LocalVerifier, load_local_verifier

MODEL_THRESHOLD = 0.88


def _cluster(id, templates):
    return {"id": id, "intent": "배송_날짜_질문", "category": "식품", "rep_question": "언제 와요?",
            "templates": templates, "slots": []}


class FakeEngine:
    """semcache_core 1.0.0 Engine.recommend()와 같은 모양의 결과를 돌려준다."""

    rule = {"verifier": MODEL_THRESHOLD, "different_intent_margin": 0.1}
    meta = {"model_version": "bge_top5_x", "core_version": "1.0.0", "encoder": {"revision": "5617a9f6"}}
    categories = ("식품", "의류")
    folder = "/nonexistent"  # validation/ 파일이 없는 묶음 (곡선·예시 없음)

    def __init__(self, hit=True, templates=("{날짜}에 출고됩니다.", "보통 {숫자}일 걸립니다."), folder=None):
        self.hit, self.templates, self.calls = hit, list(templates), []
        if folder:
            self.folder = folder

    def recommend(self, text, category, threshold=None):
        self.calls.append((text, category, threshold))
        return {
            "hit": self.hit, "reason": "accepted" if self.hit else "below_threshold", "policy": "all",
            "probability": 0.91 if self.hit else 0.4, "similarity": 0.93, "margin": 0.5,
            "cluster": _cluster(7, self.templates),  # 최종 재판정 후보. 미적중이어도 후보 답장을 준다
            "nearest_cluster": _cluster(3, ["다른 답장"]),
        }


def test_converts_engine_result():
    engine = FakeEngine()
    verifier = LocalVerifier(engine, "v1")
    result = verifier.recommend("배송 언제 와요?", "식품", 0.85)
    assert engine.calls == [("배송 언제 와요?", "식품", 0.85)]  # 요청 기준값을 그대로 넘긴다
    assert result.hit is True and result.policy == "all"
    assert result.similarity == 0.93 and result.hit_prob == 0.91
    # 코사인 1위(nearest_cluster)가 아니라 최종 재판정 후보(cluster)를 쓴다
    assert result.cluster == {"id": 7, "intent": "배송_날짜_질문", "rep_question": "언제 와요?"}
    assert result.templates == [
        {"text": "{날짜}에 출고됩니다.", "slots": ["날짜"]},
        {"text": "보통 {숫자}일 걸립니다.", "slots": ["숫자"]},
    ]


def test_unknown_category_goes_to_llm():
    engine = FakeEngine()
    result = LocalVerifier(engine, "v1").recommend("배송 언제 와요?", "꽃집", None)
    assert result.hit is False and result.templates == [] and engine.calls == []


def test_reports_bundle_info():
    verifier = LocalVerifier(FakeEngine(), "v1")
    assert (verifier.name, verifier.model_name, verifier.model_version) == ("local", "shi-semantic-cache", "v1")
    assert (verifier.bundle_version, verifier.embedding_revision, verifier.core_version) == ("bge_top5_x", "5617a9f6", "1.0.0")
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


def _bundle_with_validation(tmp_path):
    validation = tmp_path / "validation"
    validation.mkdir()
    (validation / "threshold_curve.csv").write_text(
        "\ufeffthreshold,hit_rate,accuracy,correct_per_100,wrong_per_100,llm_per_100,evaluated_on,fixed_margin\n"
        "0.5,0.6,0.75,45.0,15.0,40.0,historical_validation_GPU_FP16,0.1\n"
        "0.88,0.25,0.95,23.75,1.25,75.0,historical_validation_GPU_FP16,0.1\n",
        encoding="utf-8",
    )
    expected = lambda hit: json.dumps({"hit": hit, "reason": "accepted" if hit else "below_threshold"}).replace('"', '""')
    (validation / "category_examples.csv").write_text(
        "\ufeffcategory,text,expected,purpose\n"
        f'식품,오늘 발송되나요?,"{expected(True)}",demo\n'
        f'의류,세탁기 돼요?,"{expected(False)}",demo\n',
        encoding="utf-8",
    )
    return str(tmp_path)


def test_curve_and_examples_come_from_model(client, tmp_path):
    """실제 모델이면 곡선·예시를 그 모델의 전달 폴더에서 읽는다 (모델을 바꾸면 함께 바뀐다)."""
    client.app.state.models.verifier = LocalVerifier(FakeEngine(folder=_bundle_with_validation(tmp_path)), "v1")
    body = client.get("/api/simulation").json()
    assert body["source"] == "model" and body["model_version"] == "v1"
    assert body["evaluated_on"] == "historical_validation_GPU_FP16"
    assert [row["threshold"] for row in body["rows"]] == [0.5, 0.88]
    assert body["default_threshold"] == MODEL_THRESHOLD
    assert client.get("/api/examples").json() == [
        {"category": "식품", "text": "오늘 발송되나요?", "expected": "hit"},
        {"category": "의류", "text": "세탁기 돼요?", "expected": "miss"},
    ]
    assert client.get("/api/examples", params={"category": "의류"}).json()[0]["expected"] == "miss"


def test_model_without_validation_files_uses_mock_data(client):
    client.app.state.models.verifier = LocalVerifier(FakeEngine(), "v1")
    assert client.get("/api/simulation").json()["source"] == "mock"
    assert len(client.get("/api/examples").json()) == 24  # 임시 예시


# ---------- 실제 전달 폴더 (선택) ----------

MODEL_DIR = os.environ.get("TEST_MODEL_DIR", "/workspace/ml-pipeline/data/10_delivery")
MODEL_VERSION = os.environ.get("TEST_MODEL_VERSION", "bge_top5_lgbm_20261012_cpu")
real_model = pytest.mark.skipif(
    os.environ.get("RUN_MODEL_TESTS") != "1" or not (Path(MODEL_DIR) / MODEL_VERSION).is_dir(),
    reason="실제 모델 확인은 RUN_MODEL_TESTS=1과 전달 폴더가 있을 때만",
)


@real_model
def test_real_bundle_end_to_end(settings):
    app = create_app(settings.model_copy(update={
        "model_source": "local", "model_dir": MODEL_DIR, "model_version": MODEL_VERSION, "model_admin_token": "t",
    }))
    for thread in threading.enumerate():
        if thread.name == "model-initial-load":
            thread.join(timeout=300)
    client = TestClient(app)
    assert client.get("/readyz").status_code == 200, client.get("/readyz").json()
    info = client.get("/api/model").json()
    assert info["verifier"] == "local" and info["model_version"] == MODEL_VERSION and info["core_version"] == "1.0.0"
    assert info["default_threshold"] == MODEL_THRESHOLD
    conversation_id = client.post("/api/conversations", json={"category": "의류"}).json()["conversation_id"]
    body = client.post(
        f"/api/conversations/{conversation_id}/messages", json={"text": "사이즈 교환 가능한가요?", "category": "의류"}
    ).json()
    assert body["source"] == "cache" and body["hit"] is True and body["cost_krw"] == 0
    assert 1 <= len(body["suggestions"]) <= 2
    # 요일 불일치: 모델은 "금요일" 문의에 "금일 출고" 답장을 적중시키지만 서비스 규칙이 그 답장을 뺀다 (time_guard.py)
    friday = client.post(
        f"/api/conversations/{conversation_id}/messages", json={"text": "금요일 발송 가능한가요?", "category": "식품"}
    ).json()
    assert all("금일" not in s["text"] and "오늘" not in s["text"] for s in friday["suggestions"])
    # 곡선·예시도 이 모델의 전달 폴더에서
    simulation = client.get("/api/simulation").json()
    assert simulation["source"] == "model" and len(simulation["rows"]) == 46
    assert any(row["threshold"] == MODEL_THRESHOLD for row in simulation["rows"])
    examples = client.get("/api/examples").json()
    assert len(examples) == 70 and len({e["category"] for e in examples}) == 14
    # 같은 묶음으로 교체: 임베딩 모델을 다시 읽지 않고 공유한다
    encoder = app.state.models.verifier.engine.encoder
    response = client.post("/admin/reload", json={"version": MODEL_VERSION}, headers={"Authorization": "Bearer t"})
    assert response.status_code == 200, response.json()
    assert app.state.models.verifier.engine.encoder is encoder
