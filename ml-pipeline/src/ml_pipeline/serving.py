"""백엔드 계약의 시험 API. 새 모델 검증이 끝날 때만 교체하고 실패하면 기존 모델을 유지한다."""
from contextlib import asynccontextmanager, closing
from datetime import datetime, timezone
import hashlib
import hmac
import logging
import os
from pathlib import Path
import threading
from time import perf_counter
import pandas as pd
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field
from ml_pipeline.mlops.monitoring import InferenceMonitor
logger = logging.getLogger(__name__)

class Query(BaseModel):
    """새 문의. 의도 정답을 입력받지 않는다."""
    text: str = Field(min_length=1, max_length=2000)
    category: str = Field(min_length=1, max_length=120)

class SuggestRequest(BaseModel):
    """한 요청에 문의 1~64건."""
    queries: list[Query] = Field(min_length=1, max_length=64)
    threshold: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False, strict=True)

class ReloadRequest(BaseModel):
    """운영은 version 지정. 개발용 로컬 폴더 입력도 별도로 제공한다."""
    version: str | None = Field(default=None, min_length=1)
    model_dir: str | None = Field(default=None, min_length=1)
    model_uri: str | None = Field(default=None, min_length=1)
    expected_version: str | None = Field(default=None, min_length=1)

class ModelService:
    """모델·버전·설정을 한 번에 교체한다. 내려받은 버전별 폴더는 서로 덮어쓰지 않는다."""

    def __init__(self, model_uri, monitor_path, model_source='mlflow', model_dir=None):
        """모델 위치·통계 DB·동시 교체를 막을 잠금을 준비한다."""
        self.model_uri, self.model_source, self.model_dir = (model_uri, model_source, model_dir)
        self.model_name = os.getenv('MLFLOW_REGISTERED_MODEL', 'shi-semantic-cache')
        self.model_store = Path(monitor_path).parent / 'model_versions'
        self.monitor = InferenceMonitor(monitor_path)
        self.model = self.version = self.bundle_version = self.reference = self.error = self.loaded_at = None
        self.load_seconds = 0.0
        self.lock = threading.Lock()
        self.state_lock = threading.RLock()
        self.reload_lock = threading.Lock()

    def prepare(self, source, location):
        """서비스가 지정 버전을 내려받고 파일·환경·공식 샘플을 검사한다. 기존 모델은 건드리지 않는다."""
        from ml_pipeline.mlops.handoff import fetch_bundle, load_bundle, validate_samples
        if any((os.getenv(key) for key in ('MODEL_THRESHOLD', 'SIMILARITY_THRESHOLD'))):
            raise ValueError('운영 기준값은 thresholds.json만 사용합니다. 별도 환경변수 기준값을 제거하세요.')
        if source == 'local':
            folder = Path(location)
            model = load_bundle(folder)
            version = model.metadata['model_version']
        elif source == 'mlflow':
            from mlflow import MlflowClient
            if not location.startswith('models:/'):
                raise ValueError('등록된 models:/ 모델 주소가 필요합니다.')
            identifier = location[len('models:/'):]
            client = MlflowClient()
            if '@' in identifier:
                name, alias = identifier.split('@', 1)
                record = client.get_model_version_by_alias(name, alias)
            else:
                name, requested = identifier.rsplit('/', 1)
                if not requested.isdigit():
                    raise ValueError('명시적인 MLflow 등록 버전 번호를 지정하세요.')
                record = client.get_model_version(name, requested)
            version = str(record.version)
            folder = self.model_store / hashlib.sha256(name.encode()).hexdigest()[:16] / version
            if not folder.exists():
                fetch_bundle(f'models:/{name}/{version}', folder)
            model = load_bundle(folder)
        else:
            raise ValueError('MODEL_SOURCE는 local 또는 mlflow입니다.')
        from ml_pipeline import embedding
        encoder = embedding._get_encoder(model.encoder_config)
        if encoder.get_sentence_embedding_dimension() != model.vectors.shape[1]:
            raise ValueError('BGE와 캐시 벡터 차원이 다릅니다.')
        model.encoder = encoder
        result = validate_samples(folder)
        if not result['passed']:
            raise ValueError('서비스 환경의 공식 검증 10건 결과가 다릅니다.')
        return (model, str(version), str(model.metadata['model_version']), model.metadata.get('monitoring_reference'))

    def load(self, model_dir=None, model_uri=None, expected_version=None, version=None):
        """동시 reload는 거절한다. 새 모델 준비 실패 시 위치·버전·기존 요청을 그대로 유지한다."""
        if not self.reload_lock.acquire(blocking=False):
            raise RuntimeError('이미 모델 교체 작업이 진행 중입니다.')
        started = perf_counter()
        try:
            if model_dir and model_uri or (version and (model_dir or model_uri)):
                raise ValueError('version 또는 개발용 위치 하나만 지정하세요.')
            source = 'local' if model_dir else 'mlflow' if model_uri or version else self.model_source
            if version:
                if not version.isdigit():
                    raise ValueError('MLflow 등록 버전은 숫자 문자열입니다.')
                location = f'models:/{self.model_name}/{version}'
                expected_version = version
            else:
                location = model_dir or model_uri or (self.model_dir if source == 'local' else self.model_uri)
            if not location:
                raise ValueError('모델 위치가 없습니다.')
            model, registry_version, bundle_version, reference = self.prepare(source, location)
            actual = registry_version if source == 'mlflow' else bundle_version
            if expected_version and str(expected_version) != actual:
                raise ValueError('읽은 모델 버전이 요청 버전과 다릅니다.')
            with self.state_lock:
                self.model, self.version, self.bundle_version, self.reference = (model, registry_version, bundle_version, reference)
                self.model_source = source
                if source == 'local':
                    self.model_dir = location
                else:
                    self.model_uri = location
                self.error = None
                self.loaded_at = datetime.now(timezone.utc).isoformat()
                self.load_seconds = perf_counter() - started
            return True
        except Exception as error:
            with self.state_lock:
                self.error = type(error).__name__
            logger.warning('새 모델 준비 실패(%s). 기존 모델을 유지합니다.', self.error)
            return False
        finally:
            self.reload_lock.release()

    def describe(self):
        """API 모델 버전은 MLflow 번호. 묶음 식별자는 bundle_version으로 따로 보여준다."""
        with self.state_lock:
            metadata = getattr(self.model, 'metadata', {})
            return {'ready': self.model is not None, 'model_name': self.model_name, 'model_source': self.model_source, 'model_version': self.version, 'bundle_version': self.bundle_version, 'registry_version': self.version if self.model_source == 'mlflow' else None, 'embedding_revision': metadata.get('embedding_revision'), 'core_version': metadata.get('core_version'), 'loaded_at': self.loaded_at, 'verifier': self.model_source, 'default_threshold': getattr(self.model, 'threshold', None), 'similarity_threshold': metadata.get('candidate_similarity'), 'reloading': self.reload_lock.locked(), 'last_reload_error': self.error}

    def predict(self, queries, threshold=None):
        """예측 중 교체돼도 모델과 표시 버전이 섞이지 않도록 함께 꺼낸다."""
        with self.state_lock:
            model, version, bundle_version, source, uri = (self.model, self.version, self.bundle_version, self.model_source, self.model_uri)
        if model is None:
            raise RuntimeError('모델이 준비되지 않았습니다.')
        frame = pd.DataFrame([query.model_dump() for query in queries])
        started = perf_counter()
        with self.lock:
            prediction = model.predict(None, frame, params={"threshold": threshold}) if threshold is not None else model.predict(None, frame)
        elapsed = (perf_counter() - started) * 1000
        self.monitor.record(prediction, frame['category'], version, elapsed)
        return {'model_uri': uri if source == 'mlflow' else None, 'model_version': version, 'bundle_version': bundle_version, 'latency_ms': elapsed, 'suggestions': prediction.to_dict('records'), 'mode': 'suggestion_requires_human_review'}

def create_app(service=None):
    """시험 API를 만든다. 실제 채팅 백엔드의 LLM·업무 DB는 이 프로젝트에 없다."""
    if service is None:
        service = ModelService(os.getenv('MLFLOW_MODEL_URI', 'models:/shi-semantic-cache@champion'), os.getenv('INFERENCE_DB', 'data/09_tracking/inference.sqlite'), os.getenv('MODEL_SOURCE', 'mlflow'), os.getenv('MODEL_DIR'))

    @asynccontextmanager
    async def lifespan(app):
        worker = None
        if service.model is None:
            worker = threading.Thread(target=service.load, daemon=True)
            worker.start()
        try:
            yield
        finally:
            if worker is not None:
                worker.join(timeout=1)
    app = FastAPI(title='SHI 답변 추천 API', lifespan=lifespan)
    app.state.service = service

    @app.get('/healthz')
    def alive():
        """API 프로세스가 살아 있는지 확인한다. 모델·통계 DB 준비는 readyz에서 확인한다."""
        return {'status': 'alive'}

    @app.get('/health')
    def health():
        if service.model is None:
            raise HTTPException(503, '사용할 모델이 없습니다.')
        return {'ready': True, 'model_version': service.version, 'model_uri': service.model_uri}

    @app.get('/readyz')
    def ready():
        """처음 로딩 중에는 503, 이전 모델과 DB가 준비되면 교체 중에도 200이다."""
        if service.model is None:
            return JSONResponse({'status': 'not ready', 'reason': '모델 준비 중'}, status_code=503)
        try:
            with closing(service.monitor.connect()) as db:
                db.execute('SELECT 1').fetchone()
        except Exception:
            return JSONResponse({'status': 'not ready', 'reason': '통계 DB 연결 실패'}, status_code=503)
        return {'status': 'ready'}

    @app.get('/api/model')
    def model_info():
        """현재 서비스가 실제로 쓰는 버전·코드·임베딩 정보를 보여준다."""
        return service.describe()

    @app.post('/admin/reload')
    def reload(request: ReloadRequest, authorization: str | None=Header(default=None)):
        """관리자 인증 후 지정 버전을 읽는다. 성공 200, 실패 422, 동시 교체 409."""
        secret = os.getenv('MODEL_ADMIN_TOKEN')
        supplied = authorization.removeprefix('Bearer ') if authorization and authorization.startswith('Bearer ') else None
        if not secret or not supplied or (not hmac.compare_digest(supplied.encode(), secret.encode())):
            raise HTTPException(401, '관리자 인증 실패')
        previous = service.version
        uri = request.model_uri
        if not request.version and (not request.model_dir) and (not uri) and (service.model_source == 'mlflow'):
            uri = f'models:/{service.model_name}@champion'
        try:
            passed = service.load(request.model_dir, uri, request.expected_version, version=request.version)
        except RuntimeError as error:
            raise HTTPException(409, str(error)) from error
        if not passed:
            return JSONResponse({'status': 'failed', 'reason': service.error, 'model_version': service.version}, status_code=422)
        return {'status': 'reloaded', 'model_version': service.version, 'previous_version': previous, 'load_seconds': service.load_seconds}

    @app.post('/suggest')
    def suggest(request: SuggestRequest):
        if service.model is None:
            raise HTTPException(503, '모델이 준비되지 않았습니다.')
        try:
            return service.predict(request.queries, request.threshold)
        except ValueError as error:
            raise HTTPException(400, str(error)) from error

    @app.get('/monitoring')
    def monitoring():
        with service.state_lock:
            version, reference = (service.version, service.reference)
        return service.monitor.summarize(version, reference)

    @app.get('/metrics', response_class=PlainTextResponse)
    def metrics():
        values = monitoring()
        return '\n'.join((f'shi_{key} {float(value)}' for key, value in values.items() if isinstance(value, (int, float)) and value is not None)) + '\n'
    return app
