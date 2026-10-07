"""03 재사용 판단 학습: 비슷한 캐시를 찾아도 정말 의도가 맞는지 한 번 더 판단한다.

흐름: 문의를 숫자로 바꾸기 → 가까운 캐시 후보 찾기 → 비교 특징 33개 만들기
      → LightGBM 학습 → 검증·테스트 후보에 점수 붙이기.
특징(feature)은 '얼마나 비슷한가', '문장 길이가 얼마나 다른가' 같은 판단 재료다.
라벨(label)은 학습 때 알려 주는 정답이며, 여기서는 문의와 캐시의 의도가 같은지다.
LightGBM은 여러 결정나무를 이어서 틀린 판단을 줄여 가는 분류 모델이다.
문의 임베딩은 설정에 따라 GPU를 쓰고, 여기의 LightGBM 학습은 CPU에서 실행한다."""

import logging
from time import perf_counter

import lightgbm as lgb
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from ml_pipeline.embedding import encode_texts, release_encoder
from ml_pipeline.features import FEATURES, features
from ml_pipeline.pipelines.cache_building.nodes import consultation_bucket

logger = logging.getLogger(__name__)


def top_two(vectors, cache_vectors, batch_size=1024):
    """[보조 함수] 문의마다 가장 비슷한 대표 문의 1등·2등을 찾는다.
    
    입력: 문의 벡터(vectors), 캐시 대표 문의 벡터(cache_vectors), 검색 묶음 크기.
    처리: 문의 묶음과 캐시 벡터를 곱해 유사도 점수를 계산하고 높은 두 개를 고른다.
    출력 순서: 1등 유사도, 2등 유사도, 1등 캐시의 행 번호.
    
    encode_texts가 길이를 1로 맞춘 벡터를 만들므로 내적은 코사인 유사도에 해당한다.
    코사인 유사도는 두 숫자 목록이 향하는 방향이 얼마나 비슷한지를 나타내는 점수다.
    예: 1등 0.91, 2등 0.60이면 차이가 크지만 둘 다 0.91이면 판단이 더 애매할 수 있다.
    점수가 같으면 캐시에 먼저 나온 행을 우선하여 재실행 결과를 일정하게 만든다.
    캐시는 적어도 2개 필요하다. 유사도 점수를 정답일 확률로 해석하면 안 된다."""
    if len(cache_vectors) < 2 or cache_vectors.ndim != 2:
        raise ValueError("후보 검색에는 캐시 대표 임베딩이 2개 이상 필요합니다.")
    if vectors.shape[1] != cache_vectors.shape[1]:
        raise ValueError("문의와 캐시 임베딩의 차원이 다릅니다.")
    first, second = np.empty(len(vectors), np.float32), np.empty(len(vectors), np.float32)
    indices = np.empty(len(vectors), np.int64)
    for start in range(0, len(vectors), batch_size):
        stop = min(start + batch_size, len(vectors))
        # 이번 문의 묶음 × 전체 캐시: 각 문의가 각 대표 문의와 얼마나 비슷한지 계산한다.
        similarity = vectors[start:stop] @ cache_vectors.T
        # Stable sorting gives reproducible tie handling in small cache tables.
        order = np.argsort(-similarity, axis=1, kind="stable")[:, :2]
        scores = np.take_along_axis(similarity, order, axis=1)
        first[start:stop], second[start:stop], indices[start:stop] = scores[:, 0], scores[:, 1], order[:, 0]
    return first, second, indices


def make_candidates(queries, vectors, cache, cache_vectors, config):
    """[후보 생성의 실제 처리] 문의마다 가장 가까운 캐시를 연결하고 판단 재료를 만든다.
    
    입력: 문의 표·벡터, 캐시 표·벡터, 후보 유사도 기준 등의 config.
    처리:
        1. 대표 문의 1등·2등 유사도를 계산하고 1등 캐시를 문의에 붙인다.
        2. 1등 점수가 candidate_similarity 이상이면 keep=True로 후보 표시한다. 기본은 0.80이다.
        3. 문의 의도와 캐시의 대표 의도가 같으면 y=1, 다르면 y=0으로 정답표를 만든다.
        4. keep=True인 문의에 대해 features가 정한 비교 특징 33개를 계산한다.
    출력: 원래 문의 행을 유지하면서 캐시 위치·답변·특징·keep·y가 붙은 표.
    
    특징에는 유사도, 1등·2등 점수 차이, 군집 순도, 문장 길이, 겹치는 표현 등이 있다.
    문장 길이 비교의 상대는 캐시의 대표 문의(rep_text)이며 가게 답변이 아니다.
    숫자 관련 특징은 두 문의에 숫자가 있는지 비교하며, 숫자의 실제 값이 같은지는 확인하지 않는다.
    y는 학습·평가 정답으로 따로 쓰고 FEATURES에는 넣지 않는다. 정답을 입력으로 주면 안 된다.
    keep=False 행도 남겨야 나중에 전체 문의 중 얼마나 채택했는지 계산할 수 있다.
    이 정답은 의도 이름표의 일치 여부로, 답변 문구 자체가 정확하다는 사람의 평가는 아니다."""
    if len(queries) != len(vectors) or len(cache) != len(cache_vectors):
        raise ValueError("문의·캐시와 각 임베딩의 행 수가 일치하지 않습니다.")
    first, second, indices = top_two(vectors, cache_vectors, config["lookup_batch_size"])
    result = queries.reset_index(drop=True).copy()
    # 1. 너무 안 닮은 후보는 이후 학습·채택 대상에서 제외하되, 문의 행 자체는 유지한다.
    result["keep"] = first >= config["candidate_similarity"]
    # 2. y는 맞음=1/다름=0 정답표다. 모델의 입력 FEATURES에 넣지 않는다.
    result["y"] = (result["intent"].to_numpy() == cache["intent"].to_numpy()[indices]).astype(np.int8)
    result["cache_row"] = indices
    result["rep_text"] = cache["rep_text"].to_numpy()[indices]
    result["reply1"] = cache["reply1"].to_numpy()[indices]
    result["sim_second"] = second
    for name in FEATURES:
        result[name] = np.nan
    result["sim"], result["sim_gap"] = first, first - second
    # 3. 충분히 비슷한 후보에 대해서만 비용이 드는 33개 특징을 완성한다.
    selected = np.flatnonzero(result["keep"].to_numpy())
    for start in range(0, len(selected), config["lookup_batch_size"]):
        rows = selected[start:start + config["lookup_batch_size"]]
        pair_features = features(
            queries.iloc[rows].reset_index(drop=True), first[rows], second[rows], indices[rows], cache
        )
        result.loc[rows, FEATURES] = pair_features.to_numpy()
    logger.info("문의 %s건 → 유사도 %.2f 이상 후보 %s건", f"{len(result):,}", config["candidate_similarity"], f"{len(selected):,}")
    return result


def prepare_verifier_candidates(train, val, test, cache, cache_vectors, embedding_config, verifier_config):
    """[노드 09] 학습·검증·테스트 문의에 캐시 후보와 33개 특징을 각각 붙인다.
    
    입력:
        train/val/test: 역할별 문의 표 3개.
        cache/cache_vectors: 저장해 둔 대표 문의·답변과 검색용 벡터.
        embedding_config/verifier_config: BGE와 후보 검색 설정.
    처리: 세 자료를 섞지 않고 각각 문의 임베딩 → make_candidates 순서로 처리한다.
    출력 순서: train_candidates, val_candidates, test_candidates.
    
    예: 시험 문제에 '참고할 기존 답안'과 '얼마나 비슷한지'를 붙여 주는 준비 과정이다.
    BGE를 이용해 문장을 바꾸지만 이 단계에서 LightGBM이나 BGE를 새로 학습하지 않는다.
    CPU 계산의 스레드 수를 제한하고, 마지막에는 임베딩 모델 참조를 정리한다."""
    outputs = []
    try:
        with threadpool_limits(limits=verifier_config["n_jobs"]):
            for queries in (train, val, test):
                vectors = encode_texts(queries["text"], embedding_config)
                outputs.append(make_candidates(queries, vectors, cache, cache_vectors, verifier_config))
        return tuple(outputs)
    finally:
        release_encoder()


def train_cache_verifier(candidates, config, embedding_config, cache=None, cache_vectors=None, cache_provenance=None):
    """[노드 10] 의도가 맞는 재사용 후보를 구별하는 LightGBM을 학습한다.
    
    입력: 학습 후보 표, LightGBM/BGE 설정, 선택적인 캐시 표·벡터(전달 지문 기록용).
    처리:
        1. keep=True인 후보만 모으고 y=0과 y=1이 둘 다 있는지 확인한다.
        2. T 상담을 해시로 약 90% 학습, 약 10% 학습 중 점검용으로 나눈다.
        3. 33개 FEATURES를 입력, y를 정답으로 주어 LightGBM을 학습한다.
        4. 점검 성능이 설정한 횟수 동안 나아지지 않으면 조기 종료한다.
        5. 사용한 특징, 행 수, 실제 학습 반복 수와 BGE 설정을 기록한다.
    출력: 학습된 모델(verifier_model)과 학습 내역(verifier_metadata).
    
    예: 유사도는 높아도 '환불'과 '교환'의 의도가 다르면 거절하도록 판단을 배운다.
    조기 종료(early stopping)는 계속 공부해도 점검 성적이 나아지지 않을 때 멈추는 것이다.
    이 점검용 10%는 T 안에서 고르며, 채택 기준을 고르는 V의 val과는 용도가 다르다.
    여기가 실제 판단 모델을 학습하는 단계다. CPU에서 학습하며 BGE 가중치는 바꾸지 않는다."""
    # 학습하기 전에 캐시 생성 근거를 확인한다. 다른 BGE 설정/행 순서면 먼저 멈춘다.
    from ml_pipeline.handoff import environment_snapshot, cache_fingerprint
    fingerprint = cache_fingerprint(cache, cache_vectors) if cache is not None and cache_vectors is not None else None
    provenance = cache_provenance or {}
    if provenance:
        matches = (provenance.get("cache_fingerprint") == fingerprint
                   and provenance.get("embedding_model") == embedding_config["model_name"]
                   and provenance.get("max_seq_length") == embedding_config["max_seq_length"]
                   and provenance.get("embedding_revision") == embedding_config.get("revision"))
        if not matches:
            raise ValueError("캐시 생성 기록과 학습 입력/BGE 설정이 다릅니다. 캐시와 후보를 같은 설정으로 다시 생성하세요.")
    training = candidates.loc[candidates["keep"]].reset_index(drop=True)
    if training.empty or training["y"].nunique() < 2:
        raise ValueError("LightGBM 학습 후보에 정답·오답이 모두 필요합니다. 학습 표본과 유사도 기준을 확인하세요.")
    # 같은 상담을 통째로 학습 또는 조기 종료 점검에 배정한다. 비율은 대략 90:10이다.
    inner = training["consult_id"].map(lambda value: consultation_bucket(value, 10)).eq(0)
    for subset in (training.loc[~inner], training.loc[inner]):
        if subset.empty or subset["y"].nunique() < 2:
            raise ValueError("학습 내부 90/10 분할에 정답·오답이 부족합니다. n_train을 늘리세요.")
    clf = lgb.LGBMClassifier(
        n_estimators=config["n_estimators"], learning_rate=config["learning_rate"],
        num_leaves=config["num_leaves"], min_child_samples=config["min_child_samples"],
        subsample=config["subsample"], subsample_freq=1, colsample_bytree=config["colsample_bytree"],
        metric="average_precision", random_state=config["seed"], n_jobs=config["n_jobs"], verbose=-1,
    )
    # 특징은 판단 재료, y는 정답이다. T의 점검 자료로 공부를 언제 멈출지 정한다.
    started = perf_counter()
    clf.fit(
        training.loc[~inner, FEATURES], training.loc[~inner, "y"],
        eval_set=[(training.loc[inner, FEATURES], training.loc[inner, "y"])],
        callbacks=[lgb.early_stopping(config["early_stopping_rounds"], verbose=False)],
    )
    # 실제 학습 초만 저장한다. 검색·예측·보고서 작성 시간은 포함하지 않는다.
    clf._shi_fit_seconds = perf_counter() - started
    metadata = {
        "fit_seconds": clf._shi_fit_seconds,
        "model": "LightGBM", "label": "intent_clean", "feature_names": FEATURES,
        "feature_count": len(FEATURES), "training_candidates": len(training),
        "fit_rows": int((~inner).sum()), "early_stopping_rows": int(inner.sum()),
        "best_iteration": int(clf.best_iteration_), "early_stopping_split": "T consultations, md5 % 10 == 0",
        "candidate_similarity": float(config["candidate_similarity"]),
        "embedding_model": embedding_config["model_name"], "embedding_revision": embedding_config.get("revision"),
        "max_seq_length": int(embedding_config["max_seq_length"]),
    }
    # 전달 때 현재 PC 버전을 과거 학습 버전으로 기록하지 않도록, 학습 순간에 남긴다.
    # 캐시·벡터는 지문 계산에만 사용한다. val/test 정답을 모델 학습에 넣지 않는다.
    from datetime import datetime, timezone
    metadata["trained_at"] = datetime.now(timezone.utc).isoformat()
    metadata["training_environment"] = environment_snapshot()
    metadata["cache_fingerprint"] = fingerprint
    metadata["cache_generation_verified"] = bool(provenance)
    # 현재 설정에 해시가 있어도, 오래된 벡터의 생성 기록이 없으면 확인됐다고 하지 않는다.
    metadata["embedding_revision_at_training"] = provenance.get("embedding_revision")
    metadata["embedding_revision_source"] = "cache_creation_record" if provenance else "original_training_revision_unknown"
    return clf, metadata


def score_cache_candidates(clf, val, test):
    """[노드 11] 학습된 판단 모델로 검증·테스트 후보의 점수를 계산한다.
    
    입력: 학습된 모델(clf), 검증 후보(val), 최종 평가 후보(test).
    처리:
        1. 모델이 학습한 특징 이름·순서가 현재 33개 특징과 같은지 확인한다.
        2. keep=True인 후보에 predict_proba를 적용해 y=1 쪽 점수를 얻는다.
        3. 점수를 p 컬럼에 넣고, 후보가 아닌 행의 p는 0으로 둔다.
    출력 순서: 점수가 붙은 검증 표(val_scored), 테스트 표(test_scored).
    
    예: p=0.92는 모델이 의도 일치 쪽으로 높은 점수를 줬다는 뜻이다.
    점수를 붙이는 단계이며, 기준을 정하거나 모델을 다시 학습하는 일은 다음 단계와 구별된다.
    모델 점수 0.92만으로 실제 답변 정확도 92%가 보장되는 것은 아니다."""
    if list(clf.feature_name_) != FEATURES:
        raise ValueError("저장된 모델의 특징 순서가 현재 33개 특징과 다릅니다.")
    outputs = []
    for candidates in (val, test):
        result = candidates.copy()
        keep = result["keep"].to_numpy()
        # 후보가 아닌 문의는 점수 0으로 두고, 후보 문의에만 모델 점수를 계산한다.
        probability = np.zeros(len(result), dtype=np.float32)
        if keep.any():
            probability[keep] = clf.predict_proba(result.loc[keep, FEATURES])[:, 1]
        result["p"] = probability
        outputs.append(result)
    return tuple(outputs)
