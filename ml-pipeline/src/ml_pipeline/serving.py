"""로컬/MLflow 모델로 답변 후보를 추천하는 내부 시험 API.
새 모델을 별도로 읽고 점검한 뒤 교체한다. 준비 실패 시 기존 모델을 계속 쓴다.
실제 채팅 백엔드의 판정 함수와 요청 규격은 담당자가 확정한 규격으로 연결해야 한다.
"""
from contextlib import asynccontextmanager
import hmac
import json
import logging
import os
from pathlib import Path
import threading
from time import perf_counter

import pandas as pd
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from ml_pipeline.monitoring import InferenceMonitor

logger = logging.getLogger(__name__)


class Query(BaseModel):
    """문의 한 건. 문의 내용과 업종만 받으며 의도 정답을 요구하지 않는다."""
    text: str = Field(min_length=1, max_length=2000)
    category: str = Field(min_length=1, max_length=120)


class SuggestRequest(BaseModel):
    """한 요청에 1~64개 문의를 보낼 수 있다."""
    queries: list[Query] = Field(min_length=1, max_length=64)


class ReloadRequest(BaseModel):
    """내부 시험 API의 교체 입력. 공식 백엔드 규격이 오면 연결 도구의 설정을 맞춘다."""
    model_dir: str | None = Field(default=None, min_length=1)
    model_uri: str | None = Field(default=None, min_length=1)
    expected_version: str | None = Field(default=None, min_length=1)


class ModelService:
    """새 구성품을 점검하고 모델·버전·설정을 한 번에 교체하는 추천 서비스."""

    def __init__(self, model_uri, monitor_path, model_source="mlflow", model_dir=None):
        """모델 위치와 통계 DB를 받는다. 기존 MLflow 호출 형태도 그대로 쓸 수 있다."""
        self.model_uri = model_uri
        self.model_source = model_source
        self.model_dir = model_dir
        self.monitor = InferenceMonitor(monitor_path)
        self.model = None
        self.version = None
        self.bundle_version = None
        self.reference = None
        self.error = None
        self.lock = threading.Lock()  # GPU 예측의 동시 진입 제한.
        self.state_lock = threading.RLock()  # 모델과 버전을 함께 읽고 교체.
        self.reload_lock = threading.Lock()  # 두 교체 작업이 서로 덮어쓰지 않게 제한.

    def prepare(self, source, location):
        """새 모델을 임시 변수에서 읽고 BGE 차원까지 점검한다. 현재 모델을 손대지 않는다."""
        if source == "local":
            from ml_pipeline.handoff import load_bundle
            model = load_bundle(location)
            version = model.metadata["model_version"]
            bundle = model
            bundle_version = version
        elif source == "mlflow":
            import mlflow
            from mlflow import MlflowClient
            if not location.startswith("models:/"):
                raise ValueError("등록된 models:/ 모델 주소를 지정하세요.")
            identifier = location[len("models:/"):]
            client = MlflowClient()
            if "@" in identifier:
                name, alias = identifier.split("@", 1)
                record = client.get_model_version_by_alias(name, alias)
            else:
                name, selected = identifier.rsplit("/", 1)
                record = client.get_model_version(name, selected)
            version = str(record.version)
            model = mlflow.pyfunc.load_model(f"models:/{name}/{version}")
            bundle = model.unwrap_python_model()
            bundle_version = getattr(bundle, "handoff_metadata", {}).get("model_version", version)
        else:
            raise ValueError("MODEL_SOURCE는 local 또는 mlflow로 지정하세요.")
        # 서비스 설정이 있으면 포장된 기본 기준보다 우선한다. 원본 파일은 수정하지 않는다.
        from ml_pipeline.handoff import threshold_override
        bundle.threshold = threshold_override("MODEL_THRESHOLD", bundle.threshold)
        bundle.metadata["candidate_similarity"] = threshold_override("SIMILARITY_THRESHOLD", bundle.metadata["candidate_similarity"])
        from ml_pipeline import embedding
        encoder = embedding._get_encoder(bundle.encoder_config)
        if encoder.get_sentence_embedding_dimension() != bundle.vectors.shape[1]:
            raise ValueError("BGE와 캐시 벡터의 차원이 다릅니다.")
        bundle.encoder = encoder
        return model, str(version), str(bundle_version), bundle.metadata.get("monitoring_reference")

    def load(self, model_dir=None, model_uri=None, expected_version=None):
        """읽기·검사가 모두 성공할 때만 교체한다. 실패해도 기존 모델·버전·위치를 유지한다."""
        if not self.reload_lock.acquire(blocking=False):
            raise RuntimeError("이미 모델 교체 작업이 진행 중입니다.")
        try:
            if model_dir and model_uri:
                raise ValueError("model_dir와 model_uri 중 하나만 지정하세요.")
            source = "local" if model_dir else "mlflow" if model_uri else self.model_source
            location = model_dir or model_uri or (self.model_dir if source == "local" else self.model_uri)
            if not location:
                raise ValueError("모델 위치가 없습니다.")
            model, version, bundle_version, reference = self.prepare(source, location)
            if expected_version and expected_version != bundle_version:
                raise ValueError("읽은 모델 버전이 요청한 버전과 다릅니다.")
            # 새 모델 준비 중에도 예측은 기존 구성품을 사용할 수 있다.
            with self.state_lock:
                self.model, self.version, self.bundle_version, self.reference = model, version, bundle_version, reference
                self.model_source = source
                if source == "local":
                    self.model_dir = location
                else:
                    self.model_uri = location
                self.error = None
            return True
        except Exception as error:
            with self.state_lock:
                self.error = type(error).__name__
            logger.warning("새 모델 준비 실패(%s). 기존 모델을 유지합니다.", self.error)
            return False
        finally:
            self.reload_lock.release()

    def describe(self):
        """읽기 준비 여부와 실제 전달 버전/Registry 번호를 함께 반환한다."""
        with self.state_lock:
            bundle = self.model if self.model_source == "local" else self.model.unwrap_python_model() if self.model else None
            return {"ready": self.model is not None, "model_source": self.model_source,
                    "model_version": self.bundle_version, "registry_version": self.version if self.model_source == "mlflow" else None,
                    "default_threshold": bundle.threshold if bundle else None,
                    "similarity_threshold": bundle.metadata["candidate_similarity"] if bundle else None,
                    "reloading": self.reload_lock.locked(), "last_reload_error": self.error}

    def predict(self, queries):
        """모델과 버전을 함께 꺼내 예측한다. 중간에 교체돼도 결과 버전이 섞이지 않는다."""
        with self.state_lock:
            model, version, bundle_version = self.model, self.version, self.bundle_version
            source, uri = self.model_source, self.model_uri
        if model is None:
            raise RuntimeError("모델이 준비되지 않았습니다.")
        frame = pd.DataFrame([query.model_dump() for query in queries])
        started = perf_counter()
        with self.lock:
            prediction = model.predict(None, frame) if source == "local" else model.predict(frame)
        elapsed = (perf_counter() - started) * 1000
        self.monitor.record(prediction, frame["category"], version, elapsed)
        return {"model_uri": uri if source == "mlflow" else None, "model_version": version,
                "bundle_version": bundle_version, "latency_ms": elapsed,
                "suggestions": prediction.to_dict("records"), "mode": "suggestion_requires_human_review"}


def create_app(service=None):
    """로컬 시험 API를 만든다. 관리자 토큰이 없으면 교체 기능은 비활성화한다."""
    if service is None:
        service = ModelService(os.getenv("MLFLOW_MODEL_URI", "models:/shi-semantic-cache@champion"),
                               os.getenv("INFERENCE_DB", "data/09_tracking/inference.sqlite"),
                               os.getenv("MODEL_SOURCE", "mlflow"), os.getenv("MODEL_DIR"))

    @asynccontextmanager
    async def lifespan(app):
        """시작 때 한 번 읽는다. 이후 교체는 인증된 관리자 요청으로 실행한다."""
        service.load()
        yield

    app = FastAPI(title="SHI 답변 추천 API", lifespan=lifespan)
    app.state.service = service

    @app.get("/health")
    def health():
        """기존 상태 점검 경로. 모델이 준비되지 않았으면 503을 반환한다."""
        if service.model is None:
            raise HTTPException(503, "사용할 모델이 없습니다. 모델 위치와 준비 상태를 확인하세요.")
        return {"ready": True, "model_version": service.version, "model_uri": service.model_uri}

    @app.get("/readyz")
    def ready():
        """준비 상태를 반환한다. 교체 중에도 기존 모델을 쓸 수 있으면 200이다."""
        description = service.describe()
        if not description["ready"]:
            raise HTTPException(503, "모델이 아직 준비되지 않았습니다.")
        return description

    @app.get("/api/model")
    def model_info():
        """meta.json의 전달 모델 버전을 보여준다. Registry 번호는 별도 항목이다."""
        return service.describe()

    @app.post("/admin/reload")
    def reload(request: ReloadRequest, x_admin_token: str | None = Header(default=None)):
        """관리자 토큰을 확인하고 새 모델을 검사한다. 실패하면 기존 모델을 유지한다."""
        secret = os.getenv("BACKEND_ADMIN_TOKEN")
        if not secret:
            raise HTTPException(503, "관리자 교체 기능이 설정되지 않았습니다.")
        if not x_admin_token or not hmac.compare_digest(x_admin_token.encode(), secret.encode()):
            raise HTTPException(403, "관리자 인증 실패")
        if request.model_dir and request.model_uri:
            raise HTTPException(422, "model_dir와 model_uri 중 하나만 지정하세요.")
        try:
            passed = service.load(request.model_dir, request.model_uri, request.expected_version)
        except RuntimeError as error:
            raise HTTPException(409, str(error)) from error
        if not passed:
            raise HTTPException(503, "새 모델 준비 실패. 기존 모델을 유지했습니다.")
        return service.describe()

    @app.post("/suggest")
    def suggest(request: SuggestRequest):
        """답변 틀을 추천한다. 문의 원문은 관측 DB에 기록하지 않는다."""
        if service.model is None:
            raise HTTPException(503, "모델이 준비되지 않았습니다.")
        try:
            return service.predict(request.queries)
        except ValueError as error:
            raise HTTPException(400, str(error)) from error

    @app.get("/monitoring")
    def monitoring():
        """이용률·지연·분포 변화만 반환한다. 운영 정답 없이 정밀도를 만들지 않는다."""
        with service.state_lock:
            version, reference = service.version, service.reference
        return service.monitor.summarize(version, reference)

    @app.get("/metrics", response_class=PlainTextResponse)
    def metrics():
        """Prometheus가 읽을 집계 숫자를 반환한다."""
        with service.state_lock:
            version, reference = service.version, service.reference
        values = service.monitor.summarize(version, reference)
        return "\n".join(f"shi_{key} {float(value)}" for key, value in values.items()
                         if isinstance(value, (int, float)) and not isinstance(value, bool) and value is not None) + "\n"

    return app
