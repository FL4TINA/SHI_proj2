"""전체 문의 정책 1개의 판정기: 문의 → 임베딩 → 캐시 → 특징 33개 → LightGBM → 추천.
캐시와 모델은 로컬 파일로 읽고, BGE 가중치는 고정 revision으로 HF_HOME에 받는다."""
import os
import re
import threading

import numpy as np
import pandas as pd

from . import embedding
from .contract import read_bundle
from .features import features


def top_two(vectors, cache_vectors, batch_size=1024):
    """코사인 1등·2등과 1등 행 번호. 동점이면 앞선 캐시 행을 고른다."""
    if cache_vectors.ndim != 2 or len(cache_vectors) < 2 or vectors.shape[1] != cache_vectors.shape[1]:
        raise ValueError("후보 검색용 캐시 크기 또는 임베딩 차원이 잘못됐습니다.")
    first, second = np.empty(len(vectors), np.float32), np.empty(len(vectors), np.float32)
    indices = np.empty(len(vectors), np.int64)
    for start in range(0, len(vectors), batch_size):
        stop = min(start + batch_size, len(vectors))
        similarity = vectors[start:stop] @ cache_vectors.T
        order = np.argsort(-similarity, axis=1, kind="stable")[:, :2]
        scores = np.take_along_axis(similarity, order, axis=1)
        first[start:stop], second[start:stop], indices[start:stop] = scores[:, 0], scores[:, 1], order[:, 0]
    return first, second, indices


class DecisionEngine:
    """Kedro/MLflow 없이 백엔드에서 import해서 사용할 실제 판정 객체."""

    def __init__(self, folder, check_environment=True):
        """파일·특징·코드 버전을 확인한다. 전송한 가중치가 아니라 HF revision을 사용한다."""
        meta, thresholds, self.cache, self.vectors, self.clf = read_bundle(folder, check_environment)
        self.metadata = {**meta, "candidate_similarity": thresholds["similarity_filter"]}
        self.threshold = thresholds["policies"]["all"]["verifier"]
        self.encoder_config = {"model_name": meta["embedding_model"], "revision": meta["embedding_revision"],
                               "max_seq_length": meta["max_seq_length"], "device": os.getenv("SERVING_DEVICE", "auto"),
                               "cpu_threads": 2, "model_cache_dir": os.getenv("HF_HOME")}
        self.policy = meta.get("serving_policy", {})
        self.lock = threading.Lock()

    def predict(self, model_input):
        """입력은 text·category뿐이다. hit·군집 번호·점수·답장 틀 2개를 돌려준다."""
        if not isinstance(model_input, pd.DataFrame) or not {"text", "category"}.issubset(model_input) or not 1 <= len(model_input) <= 64:
            raise ValueError("text·category가 있는 1~64개 문의 표가 필요합니다.")
        queries = model_input[["text", "category"]].reset_index(drop=True).copy()
        for name, maximum in (("text", 2000), ("category", 120)):
            if not queries[name].map(lambda value: isinstance(value, str) and 0 < len(value.strip()) <= maximum).all():
                raise ValueError(f"{name}은 비어 있지 않은 {maximum}자 이내 문자열이어야 합니다.")
            queries[name] = queries[name].str.strip()
        with self.lock:
            encoder = getattr(self, "encoder", None)
            if encoder is None:
                encoder = embedding._get_encoder(self.encoder_config)
            # 같은 BGE를 이전/새 모델이 공유하므로 GPU 계산은 공유 잠금으로 순서를 맞춘다.
            with embedding._encoder_lock:
                vectors = encoder.encode(queries["text"].tolist(), batch_size=32, normalize_embeddings=True,
                                         convert_to_numpy=True, show_progress_bar=False).astype(np.float32)
            first, second, indices = top_two(vectors, self.vectors, 64)
            similarity_filter = self.metadata["candidate_similarity"]
            keep = np.ones(len(queries), bool) if similarity_filter is None else first >= similarity_filter
            probability = np.zeros(len(queries), float)
            if keep.any():
                x = features(queries.loc[keep].reset_index(drop=True), first[keep], second[keep], indices[keep], self.cache)
                probability[keep] = self.clf.predict(x)
        hit = keep & (probability >= self.threshold) if self.threshold is not None else np.zeros(len(queries), bool)
        allowed = self.policy.get("allowed_categories", [])
        if allowed:
            hit &= queries["category"].isin(allowed).to_numpy()
        rows = []
        for index, accepted in enumerate(hit):
            cached = self.cache.iloc[indices[index]]
            templates = [str(cached[column]) for column in ("reply1", "reply2") if str(cached[column]).strip()] if accepted else []
            cluster_id = cached["cluster"]
            if isinstance(cluster_id, np.generic):
                cluster_id = cluster_id.item()
            rows.append({"hit": bool(accepted), "accepted": bool(accepted), "cluster_id": cluster_id,
                         "similarity": float(first[index]), "probability": float(probability[index]),
                         "template": templates[0] if templates else "", "alternative_template": templates[1] if len(templates) > 1 else "",
                         "placeholders": ",".join(sorted(set(re.findall(r"\{([^{}]+)\}", " ".join(templates))))),
                         "requires_human_review": True})
        return pd.DataFrame(rows)
