"""실제 판정기(MODEL_SOURCE=local, semcache_core 1.0.0+ensemble1). 변환 규칙은 가짜 엔진으로 확인하고 (ML 라이브러리 없이 실행),
실제 전달 폴더로 하는 확인은 RUN_MODEL_TESTS=1일 때만 한다 (로딩·샘플 검증 약 40초, backend/README.md "실제 모델")."""

import json
import os
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.verifier import LocalVerifier, load_local_verifier, validate_samples

MODEL_THRESHOLD = 0.723


class FakeEngine:
    """semcache_core 1.0.0+ensemble1 Engine.recommend()와 같은 모양의 결과를 돌려준다."""

    threshold = MODEL_THRESHOLD
    model_version = "precision95-x"
    metadata = {"core_version": "1.0.0+ensemble1", "encoders": {"BGE": {"revision": "5617a9f61b02"}, "E5": {"revision": "d128750597"}}}
    categories = ("식품", "의류")

    def __init__(self, hit=True, templates=("{날짜}에 출고됩니다.", "보통 {숫자}일 걸립니다."), blocked=None, results=None):
        self.hit, self.templates, self.blocked, self.results, self.calls = hit, list(templates), blocked, results or {}, []

    def recommend(self, text, category, threshold=None):
        self.calls.append((text, category, threshold))
        if text in self.results:
            return self.results[text]
        return {
            "hit": self.hit, "similarity": 0.93, "hit_prob": 0.91 if self.hit else 0.4, "policy": "all",
            # 패키지는 9종만 slots에 넣고 {숫자}는 빠진다 (unsupported_placeholders)
            "templates": [{"text": t, "slots": [s for s in ("날짜",) if "{날짜}" in t]} for t in self.templates],
            "cluster": {"id": 7, "model_version": "precision95-x", "intent": "배송_날짜_질문", "category": "식품", "rep_question": "언제 와요?"},
            "blocked_reason": self.blocked,
        }


def test_converts_engine_result():
    engine = FakeEngine()
    result = LocalVerifier(engine, "v1").recommend("배송 언제 와요?", "식품", 0.8)
    assert engine.calls == [("배송 언제 와요?", "식품", 0.8)]  # 요청 기준값을 그대로 넘긴다
    assert result.hit is True and result.reason == "accepted" and result.policy == "all"
    assert result.similarity == 0.93 and result.hit_prob == 0.91
    assert result.cluster == {"id": 7, "intent": "배송_날짜_질문", "rep_question": "언제 와요?"}
    # 빈칸은 서비스 기준 10종으로 다시 찾는다 ({숫자} 포함)
    assert result.templates == [
        {"text": "{날짜}에 출고됩니다.", "slots": ["날짜"]},
        {"text": "보통 {숫자}일 걸립니다.", "slots": ["숫자"]},
    ]


@pytest.mark.parametrize(
    ("hit", "blocked", "reason"),
    [(False, None, "below_threshold"), (False, "query_too_short", "too_short"), (False, "no_templates", "no_template"),
     (False, "unsupported_template_slots", "no_template")],
)
def test_reason_mapping(hit, blocked, reason):
    assert LocalVerifier(FakeEngine(hit=hit, blocked=blocked), "v1").recommend("네", "식품", None).reason == reason


def test_unknown_category_goes_to_llm():
    engine = FakeEngine()
    result = LocalVerifier(engine, "v1").recommend("배송 언제 와요?", "꽃집", None)
    assert result.hit is False and result.reason == "unknown_category" and engine.calls == []


def test_reports_bundle_info():
    verifier = LocalVerifier(FakeEngine(), "v1")
    assert (verifier.name, verifier.model_name, verifier.model_version) == ("local", "shi-semantic-cache", "v1")
    assert (verifier.bundle_version, verifier.core_version) == ("precision95-x", "1.0.0+ensemble1")
    assert verifier.embedding_revision == "BGE:5617a9f, E5:d128750"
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
    conversation_id = client.post("/api/conversations", json={"category": "식품"}).json()["conversation_id"]
    body = client.post(
        f"/api/conversations/{conversation_id}/messages", json={"text": "배송 언제 와요?", "category": "식품"}
    ).json()
    assert body["threshold"] == MODEL_THRESHOLD and body["source"] == "llm"


# ---------- 전달 폴더의 곡선·예시·샘플 검증 ----------

SAMPLES = [
    {"case_id": "case_01", "text": "배송 언제 와요?", "category": "식품", "hit": True, "cluster_id": 7, "similarity": 0.93, "hit_prob": 0.91, "tolerance": 0.01},
    {"case_id": "case_02", "text": "세탁기 돼요?", "category": "의류", "hit": False, "cluster_id": 7, "similarity": 0.93, "hit_prob": 0.4, "tolerance": 0.01},
]


def _bundle(tmp_path, samples=SAMPLES):
    validation = tmp_path / "validation"
    validation.mkdir()
    (validation / "threshold_curve.csv").write_text(
        "﻿threshold,hit_rate,accuracy,correct_per_100,wrong_per_100,llm_per_100\n"
        "0.5,0.47,0.88,41.2,5.7,53.0\n0.72,0.33,0.95,31.6,1.7,66.8\n",
        encoding="utf-8",
    )
    (validation / "threshold_curve.meta.json").write_text(json.dumps({"partition": "selection validation"}), encoding="utf-8")
    (validation / "expected.json").write_text(json.dumps(samples, ensure_ascii=False), encoding="utf-8")
    return tmp_path


def test_curve_and_examples_come_from_model(client, tmp_path):
    """곡선은 전달 폴더의 threshold_curve.csv, 예시는 업종별 예시가 없으면 검증 샘플(실제 판정 결과)을 쓴다."""
    engine = FakeEngine(results={"세탁기 돼요?": {**FakeEngine(hit=False).recommend("x", "의류")}})
    client.app.state.models.verifier = LocalVerifier(engine, "v1", _bundle(tmp_path))
    body = client.get("/api/simulation").json()
    assert body["source"] == "model" and body["evaluated_on"] == "selection validation"
    assert [row["threshold"] for row in body["rows"]] == [0.5, 0.72]
    assert client.get("/api/examples").json() == [
        {"category": "식품", "text": "배송 언제 와요?", "expected": "hit"},
        {"category": "의류", "text": "세탁기 돼요?", "expected": "miss"},
    ]


def test_model_without_validation_files_uses_mock_data(client):
    client.app.state.models.verifier = LocalVerifier(FakeEngine(), "v1")
    assert client.get("/api/simulation").json()["source"] == "mock"
    assert len(client.get("/api/examples").json()) == 24  # 임시 예시


def test_validate_samples(tmp_path):
    engine = FakeEngine(results={"세탁기 돼요?": FakeEngine(hit=False).recommend("x", "의류")})
    assert validate_samples(engine, _bundle(tmp_path)) == 2


def test_validate_samples_rejects_different_result(tmp_path):
    wrong = [{**SAMPLES[0], "hit_prob": 0.5}]  # 기대 점수가 0.41 넘게 다르다
    with pytest.raises(ValueError, match="case_01"):
        validate_samples(FakeEngine(), _bundle(tmp_path, wrong))


def test_validate_samples_needs_file(tmp_path):
    with pytest.raises(FileNotFoundError):
        validate_samples(FakeEngine(), tmp_path)


# ---------- 실제 전달 폴더 (선택) ----------

MODEL_DIR = os.environ.get("TEST_MODEL_DIR", "/workspace/ml-pipeline/data/10_delivery")
MODEL_VERSION = os.environ.get("TEST_MODEL_VERSION", "full-source-split-20261014-precision95-maxcoverage-v1")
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
    assert info["verifier"] == "local" and info["model_version"] == MODEL_VERSION
    # 패키지 버전·기준값은 그 전달 폴더의 meta.json·thresholds.json과 같다 (모델을 바꿔도 테스트를 고치지 않게)
    folder = Path(MODEL_DIR) / MODEL_VERSION
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    thresholds = json.loads((folder / "thresholds.json").read_text(encoding="utf-8"))
    assert info["core_version"] == meta["core_version"]
    assert info["default_threshold"] == thresholds["policies"]["all"]["verifier"]
    conversation_id = client.post("/api/conversations", json={"category": "의류"}).json()["conversation_id"]

    def send(text, category):
        return client.post(f"/api/conversations/{conversation_id}/messages", json={"text": text, "category": category}).json()

    body = send("이 옷 세탁기 돌려도 되나요?", "의류")
    assert body["source"] == "cache" and body["hit"] is True and body["cost_krw"] == 0
    # 요일 규칙: 모델은 "금요일" 문의에 "오늘 출고" 답장을 적중시키지만 서비스 규칙이 뺀다
    friday = send("금요일 발송 가능한가요?", "식품")
    assert all("금일" not in s["text"] and "오늘" not in s["text"] for s in friday["suggestions"])
    # 곡선·예시도 이 모델의 전달 폴더에서. 곡선 파일이 없는 전달본(2026-10-14)은 임시 곡선
    simulation = client.get("/api/simulation").json()
    has_curve = (folder / "validation" / "threshold_curve.csv").is_file()
    assert simulation["source"] == ("model" if has_curve else "mock")
    assert len(client.get("/api/examples").json()) == 10
