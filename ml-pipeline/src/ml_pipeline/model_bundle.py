"""캐시·벡터·판단 모델·통과선을 한 버전으로 묶은 MLflow 모델.
다른 PC에서도 '고객 문의+업종 → 캐시 답변 추천'을 실행한다. 자동 답장 발송은 하지 않는다."""
import json
from pathlib import Path
import os
import threading

import joblib
import mlflow.pyfunc
import numpy as np
import pandas as pd

from ml_pipeline import embedding
from ml_pipeline.features import FEATURES, features
from ml_pipeline.pipelines.verifier_training.nodes import top_two


class SemanticCacheModel(mlflow.pyfunc.PythonModel):
    """MLflow가 불러올 추론 모델. 학습했던 모든 구성품을 같은 버전에서 읽는다."""

    def load_context(self, context):
        """등록된 파일에서 모델·캐시·벡터·메타데이터를 읽고 구조를 검사한다.
        BGE는 API 시작 때 준비한다. 파일 등록만 할 때는 BGE 로딩/임베딩을 실행하지 않는다."""
        self.clf = joblib.load(context.artifacts["verifier"])
        self.cache = pd.read_parquet(context.artifacts["cache"])
        self.vectors = np.load(context.artifacts["vectors"], mmap_mode="r", allow_pickle=False)
        self.metadata = json.loads(Path(context.artifacts["metadata"]).read_text(encoding="utf-8"))
        self.threshold = json.loads(Path(context.artifacts["thresholds"]).read_text(encoding="utf-8"))["methods"]["lightgbm"]["threshold"]
        if list(self.clf.feature_name_) != FEATURES or len(self.cache) != len(self.vectors) or len(self.cache) < 2:
            raise ValueError("모델 특징 또는 캐시/벡터 구조가 맞지 않습니다.")
        self.encoder_config = {"model_name": self.metadata["embedding_model"], "revision": self.metadata.get("embedding_revision"),
                               "max_seq_length": self.metadata["max_seq_length"], "device": os.getenv("SERVING_DEVICE", "auto"),
                               "cpu_threads": 2, "model_cache_dir": os.getenv("HF_HOME")}
        self.policy = self.metadata["serving_policy"]
        # 전달 폴더와 API가 같은 모델 표시를 쓰도록 meta.json의 버전을 별도로 읽는다.
        delivery = context.artifacts.get("handoff")
        self.handoff_metadata = json.loads((Path(delivery) / "meta.json").read_text(encoding="utf-8")) if delivery else {}
        # 같은 BGE에 여러 요청이 동시에 진입하여 GPU 메모리를 갑자기 늘리지 않게 한다.
        self.lock = threading.Lock()

    def load_folder(self, folder):
        """고정 이름의 전달 폴더를 읽고 MLflow와 같은 예측 함수를 사용한다.
        폴더의 구조·해시 검사는 호출자인 handoff.load_bundle이 먼저 끝낸다."""
        folder = Path(folder)
        meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
        self.clf = joblib.load(folder / "verifier_lgbm.pkl")
        self.cache = pd.read_parquet(folder / "cache_intent_clean.parquet")
        self.vectors = np.load(folder / "cache_emb.npy", mmap_mode="r", allow_pickle=False)
        self.metadata = {**meta, "candidate_similarity": meta["similarity_threshold"]}
        self.threshold = meta["default_threshold"]
        self.encoder_config = {"model_name": meta["embedding_model"], "revision": meta["embedding_revision"],
                               "max_seq_length": meta["max_seq_length"], "device": os.getenv("SERVING_DEVICE", "auto"),
                               "cpu_threads": 2, "model_cache_dir": os.getenv("HF_HOME")}
        self.policy = meta.get("serving_policy", {})
        self.lock = threading.Lock()

    def predict(self, context, model_input, params=None):
        """입력: text(문의), category(업종) 문자열 표. 최대 64건, 문의 2,000자.
        처리: BGE → 가까운 캐시 → 33개 특징 → LGB 점수 → val 통과선 적용.
        출력: 채택 여부, 유사도, 모델 점수, 추천 틀, 채워야 할 빈칸, 사람 확인 표시.
        정답 의도나 고객 이름은 입력으로 요구하지 않는다. 온라인 문의 벡터를 디스크에 쌓지 않는다."""
        import re
        if not isinstance(model_input, pd.DataFrame) or not {"text", "category"}.issubset(model_input.columns):
            raise ValueError("text와 category 컬럼이 필요합니다.")
        if not 1 <= len(model_input) <= 64:
            raise ValueError("한 번에 1~64개 문의를 보낼 수 있습니다.")
        queries = model_input[["text", "category"]].reset_index(drop=True).copy()
        for name, maximum in (("text", 2000), ("category", 120)):
            if not queries[name].map(lambda value: isinstance(value, str) and 0 < len(value.strip()) <= maximum).all():
                raise ValueError(f"{name}은 비어 있지 않은 {maximum}자 이내 문자열이어야 합니다.")
            queries[name] = queries[name].str.strip()
        with self.lock:
            # 서비스 시작 때 준비한 BGE를 모델별로 붙잡아 둔다. 새 버전 준비 중에도
            # 기존 문의가 전역 로더를 기다리거나 다른 커밋의 BGE를 쓰지 않게 한다.
            encoder = getattr(self, "encoder", None)
            if encoder is None:
                encoder = embedding._get_encoder(self.encoder_config)
            vectors = encoder.encode(queries["text"].tolist(), batch_size=32, normalize_embeddings=True,
                                     convert_to_numpy=True, show_progress_bar=False).astype(np.float32)
            first, second, indices = top_two(vectors, self.vectors, batch_size=64)
            keep = first >= self.metadata["candidate_similarity"]
            probability = np.zeros(len(queries), dtype=float)
            if keep.any():
                pair_features = features(queries.loc[keep].reset_index(drop=True), first[keep], second[keep], indices[keep], self.cache)
                probability[keep] = self.clf.predict_proba(pair_features)[:, 1]
        allowed = self.policy.get("allowed_categories", [])
        hit = keep & (probability >= self.threshold) if self.threshold is not None else np.zeros(len(queries), dtype=bool)
        if allowed:
            hit &= queries["category"].isin(allowed).to_numpy()
        rows = []
        for index, accepted in enumerate(hit):
            cached = self.cache.iloc[indices[index]]
            templates = [str(cached[column]) for column in ("reply1", "reply2") if column in cached and pd.notna(cached[column]) and str(cached[column]).strip()] if accepted else []
            rows.append({"accepted": bool(accepted), "similarity": float(first[index]), "probability": float(probability[index]),
                         "template": templates[0] if templates else "", "alternative_template": templates[1] if len(templates) > 1 else "",
                         "placeholders": ",".join(sorted(set(re.findall(r"\{([^{}]+)\}", " ".join(templates))))),
                         "requires_human_review": True})
        return pd.DataFrame(rows)
