"""학습과 서비스가 같은 규칙으로 판단하도록 공유하는 패키지. Kedro·MLflow 없이 사용한다."""
import hashlib
from pathlib import Path

__version__ = "0.1.0"


def code_hash():
    """규칙·특징·임베딩·판정 코드의 지문. 버전 이름만 같고 코드가 다른 경우도 잡는다."""
    digest = hashlib.sha256()
    root = Path(__file__).parent
    for name in ("__init__.py", "features.py", "preprocessing.py", "embedding.py", "contract.py", "model.py"):
        digest.update(name.encode())
        digest.update((root / name).read_bytes())
    return digest.hexdigest()


def load_model(folder, check_environment=True, require_ready=True):
    """검사한 전달 폴더로 판정기를 만든다. 임베딩 가중치는 첫 예측 때 받거나 캐시에서 읽는다."""
    from .model import DecisionEngine
    from .contract import validate_samples
    model = DecisionEngine(folder, check_environment=check_environment)
    if require_ready:
        meta = model.metadata
        if not meta.get("readiness", {}).get("deployable") or not meta.get("embedding_revision_verified") or meta.get("core_version") != __version__ or meta.get("core_sha256") != code_hash() or not meta.get("sample_validation", {}).get("passed"):
            raise ValueError("운영 승인·코드 버전·공식 검증 준비가 확인되지 않았습니다.")
        result = validate_samples(model, Path(folder) / "validation/sample_10.csv", Path(folder) / "validation/expected.json")
        if not result["passed"]:
            raise ValueError("서비스 환경에서 공식 검증 10건의 기대 결과가 다릅니다.")
    return model
