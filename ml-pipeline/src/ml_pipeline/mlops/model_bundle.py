"""MLflow의 예측 입구. 실제 판정은 백엔드와 같은 semcache_core를 사용한다."""
import json
from pathlib import Path
import mlflow.pyfunc
from semcache_core.model import DecisionEngine


class SemanticCacheModel(mlflow.pyfunc.PythonModel):
    """MLflow와 전달 폴더 예측을 같은 함수로 연결한다."""

    def load_context(self, context):
        """보관한 전달 폴더를 읽는다. 예전 규격을 새 규격처럼 처리하지 않는다."""
        delivery = context.artifacts.get("handoff")
        if not delivery:
            raise ValueError("전달 규격 2의 handoff artifact가 필요합니다. 새 코드로 등록하세요.")
        self.load_folder(delivery)

    def load_folder(self, folder):
        """pickle 없이 원본 형식을 읽는 공통 판정기를 만든다."""
        self.engine = DecisionEngine(folder, check_environment=False)
        self.metadata = self.engine.metadata
        self.encoder_config, self.threshold, self.vectors = self.engine.encoder_config, self.engine.threshold, self.engine.vectors
        self.handoff_metadata = json.loads((Path(folder) / "meta.json").read_text(encoding="utf-8"))

    def predict(self, context, model_input, params=None):
        """MLflow 입력을 공유 판정기로 넘긴다. 서비스에서 준비한 BGE도 함께 사용한다."""
        if hasattr(self, "encoder"):
            self.engine.encoder = self.encoder
        return self.engine.predict(model_input, threshold=(params or {}).get("threshold"))
