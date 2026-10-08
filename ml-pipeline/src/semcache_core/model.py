"""전체 문의 정책 1개의 판정기: 문의 → 임베딩 → 캐시 → 특징 11개 → LightGBM → 추천.
캐시와 모델은 로컬 파일로 읽고, BGE 가중치는 고정 revision으로 HF_HOME에 받는다."""
import os
import re
import threading

import numpy as np
import pandas as pd

from . import embedding
from .contract import read_bundle, probability as check_probability
from .encoder import encode
from .features import features
from .preprocessing import too_short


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

    def __init__(self, folder, check_environment=True, device=None):
        """파일·특징·코드 버전을 확인한다. 기본 모델은 HF 커밋, 로컬 모델은 파일 지문을 맞춘다."""
        meta, thresholds, self.cache, self.vectors, self.clf = read_bundle(folder, check_environment)
        self.metadata = {**meta, "candidate_similarity": thresholds["similarity_filter"]}
        self.threshold = thresholds["policies"]["all"]["verifier"]
        self.encoder_config = {"model_name": meta["embedding_model"], "revision": meta["embedding_revision"],
                               "max_seq_length": meta["max_seq_length"], "device": os.getenv("SERVING_DEVICE", "auto"),
                               "cpu_threads": 2, "model_cache_dir": os.getenv("HF_HOME"),
                               "pooling": (meta.get("encoder") or {}).get("pooling", "cls"),
                               "prefix": (meta.get("encoder") or {}).get("prefix", "")}
        # 로컬 모델로 학습했다면 백엔드도 같은 파일을 써야 한다. 컨테이너 경로는 전달 규격에 넣지 않는다.
        weights = (meta.get("encoder") or {}).get("weights_sha256")
        self.encoder_config["source_mode"] = os.getenv("SERVING_EMBEDDING_SOURCE", "cache_only")
        if weights:
            self.encoder_config.update(source_mode="local", local_model_dir=os.getenv("SERVING_EMBEDDING_PATH", ""), weights_sha256=weights)
        if device is not None:
            if device not in {"cpu", "cuda", "auto"}:
                raise ValueError("device는 cpu·cuda·auto 중 하나여야 합니다.")
            self.encoder_config["device"] = device
        self.policy = meta.get("serving_policy", {})
        self.lock = threading.Lock()

    def predict(self, model_input, threshold=None):
        """입력은 text·category뿐이다. hit·군집 번호·점수·답장 틀 2개를 돌려준다."""
        if not isinstance(model_input, pd.DataFrame) or not {"text", "category"}.issubset(model_input) or not 1 <= len(model_input) <= 64:
            raise ValueError("text·category가 있는 1~64개 문의 표가 필요합니다.")
        queries = model_input[["text", "category"]].reset_index(drop=True).copy()
        for name, maximum in (("text", 2000), ("category", 120)):
            if not queries[name].map(lambda value: isinstance(value, str) and bool(value.strip()) and len(value) <= maximum).all():
                raise ValueError(f"{name}은 비어 있지 않은 {maximum}자 이내 문자열이어야 합니다.")
            if name == "category":
                queries[name] = queries[name].str.strip()
        if threshold is not None:
            check_probability(threshold, "요청 기준값")
        used_threshold = self.threshold if threshold is None else threshold
        with self.lock:
            encoder = getattr(self, "encoder", None)
            if encoder is None:
                encoder = embedding._get_encoder(self.encoder_config)
            # 같은 BGE를 이전/새 모델이 공유하므로 GPU 계산은 공유 잠금으로 순서를 맞춘다.
            with embedding._encoder_lock:
                vectors = encode(encoder, queries["text"].tolist(), self.encoder_config, 32)
            first, second, indices = top_two(vectors, self.vectors, 64)
            similarity_filter = self.metadata["candidate_similarity"]
            keep = np.ones(len(queries), bool) if similarity_filter is None else first >= similarity_filter
            probability = np.zeros(len(queries), float)
            if keep.any():
                x = features(queries.loc[keep].reset_index(drop=True), first[keep], second[keep], indices[keep], self.cache)
                probability[keep] = self.clf.predict(x)
        hit = keep & (probability >= used_threshold) if used_threshold is not None else np.zeros(len(queries), bool)
        short = queries["text"].map(too_short).to_numpy()
        hit &= ~short
        allowed = self.policy.get("allowed_categories", [])
        if allowed:
            hit &= queries["category"].isin(allowed).to_numpy()
        # <삭제>로 두 답장 모두 비워진 군집은 점수가 높아도 추천하지 않는다.
        has_template = self.cache.iloc[indices][["reply1", "reply2"]].apply(lambda column: column.str.strip().ne("")).any(axis=1).to_numpy()
        hit &= has_template
        rows = []
        for index, accepted in enumerate(hit):
            cached = self.cache.iloc[indices[index]]
            # 후보는 미적중에도 보여준다. 빈 답장·같은 답장을 복제해 선택지 두 개라고 만들지 않는다.
            candidates = list(dict.fromkeys(str(cached[column]) for column in ("reply1", "reply2") if str(cached[column]).strip()))
            templates = candidates if accepted else []
            cluster_id = cached["cluster"]
            if isinstance(cluster_id, np.generic):
                cluster_id = cluster_id.item()
            rows.append({"hit": bool(accepted), "accepted": bool(accepted), "cluster_id": cluster_id,
                         "similarity": float(first[index]), "probability": float(probability[index]),
                         "template": templates[0] if templates else "", "alternative_template": templates[1] if len(templates) > 1 else "",
                         "placeholders": ",".join(sorted(set(re.findall(r"\{([^{}]+)\}", " ".join(templates))))),
                         "hit_prob": float(probability[index]), "policy": "all", "threshold": used_threshold,
                         "templates": candidates, "cluster": {"id": cluster_id, "model_version": self.metadata["model_version"],
                             "intent": str(cached["intent"]), "category": str(cached["category"]), "rep_question": str(cached["rep_text"])},
                         "requires_human_review": True, "blocked_reason": "query_too_short" if short[index] else ("no_templates" if not has_template[index] else None)})
        return pd.DataFrame(rows)

    def recommend(self, text, category, threshold=None):
        """문의 한 건을 판정한다. 요청 기준값은 기본값/공유 파일을 바꾸지 않는다. 후보는 사실의 보장이 아니다."""
        if self.metadata["candidate_similarity"] is not None:
            raise ValueError("recommend 인터페이스는 유사도 필터 없는 all 정책용입니다. 기존 필터 모델은 predict로 검증하세요.")
        return self.predict(pd.DataFrame([{"text": text, "category": category}]), threshold=threshold).iloc[0].to_dict()
