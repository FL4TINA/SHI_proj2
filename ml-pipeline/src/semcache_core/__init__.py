"""학습과 서비스가 같은 규칙으로 판단하도록 공유하는 패키지. Kedro·MLflow 없이 사용한다."""
import hashlib
from pathlib import Path

__version__ = "0.3.3"


def code_hash():
    """규칙·특징·임베딩·판정 코드의 지문. 버전 이름만 같고 코드가 다른 경우도 잡는다."""
    digest = hashlib.sha256()
    root = Path(__file__).parent
    for name in ("__init__.py", "features.py", "preprocessing.py", "embedding.py", "encoder.py", "model_assets.py", "contract.py", "model.py"):
        digest.update(name.encode())
        digest.update((root / name).read_bytes())
    return digest.hexdigest()


def load_model(folder, check_environment=True, require_ready=True, device=None):
    """검사한 전달 폴더로 판정기를 만든다. 임베딩 가중치는 캐시/선택한 로컬 폴더에서 읽는다. 다운로드는 명시적으로 허용해야 한다."""
    from .model import DecisionEngine
    from .contract import validate_samples
    model = DecisionEngine(folder, check_environment=check_environment, device=device)
    if require_ready:
        meta = model.metadata
        from .contract import feature_schema_hash
        if not meta.get("readiness", {}).get("deployable") or not meta.get("encoder") or meta.get("feature_schema_sha256") != feature_schema_hash() or not meta.get("embedding_revision_verified") or meta.get("core_version") != __version__ or meta.get("core_sha256") != code_hash() or not meta.get("sample_validation", {}).get("passed"):
            raise ValueError("운영 승인·코드 버전·공식 검증 준비가 확인되지 않았습니다.")
        result = validate_samples(model, Path(folder) / "validation/sample_10.csv", Path(folder) / "validation/expected.json")
        if not result["passed"]:
            raise ValueError("서비스 환경에서 공식 검증 10건의 기대 결과가 다릅니다.")
    return model


def load(model_dir, device="cpu", *, check_environment=True, require_ready=True):
    """백엔드용 입구. 한 번 읽은 Engine을 여러 문의에 재사용한다. 기본은 서비스 CPU다."""
    return load_model(model_dir, check_environment=check_environment, require_ready=require_ready, device=device)


def __getattr__(name):
    """Engine 이름을 제공하면서 단순 버전 조회에는 ML 라이브러리를 읽지 않는다."""
    if name == "Engine":
        from .model import DecisionEngine
        return DecisionEngine
    raise AttributeError(name)
