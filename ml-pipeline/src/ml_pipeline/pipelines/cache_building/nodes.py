"""02 임베딩과 캐시: 비슷한 문의를 묶고 나중에 꺼내 쓸 기존 답변을 고르는 단계.

임베딩(embedding)은 문장의 의미를 비교할 수 있도록 숫자 목록으로 바꾸는 것이다.
벡터(vector)는 그 숫자 목록, 군집(cluster)은 서로 비슷한 문의 묶음이다.
캐시(cache)는 새 문의에 재사용할 대표 문의·기존 답변을 모은 작은 자료집이다.

자료 선택 → BGE 임베딩 → PCA·DBSCAN 군집화 → 대표 문의·답변 선택 → 문구 교정.
BGE는 이미 학습된 모델을 이용하며, 이 코드에서 BGE의 가중치를 새로 학습하지 않는다.
config 값은 conf/base/parameters_model.yml 및 conf/local/의 덮어쓴 설정에서 온다."""

from collections import deque
import hashlib
import logging

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree
from sklearn.decomposition import PCA
from sklearn.preprocessing import normalize

from ml_pipeline.cache_helpers import build_cache, cluster_quality
from ml_pipeline.embedding import encode_texts, release_encoder
from ml_pipeline.template_rules import clean
from ml_pipeline.preprocessing.columns import CanonicalSource

logger = logging.getLogger(__name__)


def record_cache_provenance(cache, vectors, embedding_config):
    """[전달 준비 노드] 캐시를 만든 BGE 설정과 캐시·벡터의 내용/순서를 기록한다.
    모델 재학습만 할 때 현재 설정을 과거 벡터 생성 버전으로 오해하지 않게 한다.
    문의·답변 원문을 복사하지 않고 지문만 저장한다. 캐시 생성 흐름의 마지막에 실행한다."""
    from datetime import datetime, timezone
    from ml_pipeline.mlops.handoff import cache_fingerprint
    from semcache_core.encoder import encoder_spec, execution_device
    from semcache_core.model_assets import prepare_local_config
    embedding_config = prepare_local_config(embedding_config)
    device, dtype = execution_device(embedding_config)
    return {"created_at": datetime.now(timezone.utc).isoformat(),
            "embedding_model": embedding_config["model_name"], "embedding_revision": embedding_config.get("revision"),
            "encoder": encoder_spec(embedding_config), "embedding_execution": {"device": device, "dtype": dtype},
            "max_seq_length": int(embedding_config["max_seq_length"]), "cache_fingerprint": cache_fingerprint(cache, vectors)}
MODEL_COLUMNS = [
    "consult_id", "qa_id", "split", "category", "seq", "intent", "intent_clean",
    "text", "reply", "reply_tmpl", "reply_has_fact", "norm",
]


def consultation_bucket(value, modulus):
    """[보조 함수] 상담번호를 늘 같은 그룹 번호로 바꾼다.
    
    입력: 상담을 구별하는 문자열(value)과 그룹 개수(modulus).
    처리: MD5 해시로 문자열을 정수로 바꾸고 modulus로 나눈 나머지를 구한다.
    출력: 0부터 modulus - 1까지의 그룹 번호.
    
    예: 그룹이 2개면 어떤 상담은 0, 다른 상담은 1에 배정된다.
    같은 상담의 모든 발화는 같은 번호가 되므로 서로 다른 평가 그룹에 흩어지지 않는다.
    비율은 대략 균등해질 뿐, 행 수가 정확히 반반 또는 90:10이 되는 것은 아니다."""
    return int(hashlib.md5(value.encode()).hexdigest(), 16) % modulus


def _retain_sample(previous, frame, limit, rng=None):
    """qa_id의 MD5가 작은 limit개를 유지한다. 순서·배치 크기·seed가 바뀌어도 같은 행을 뽑는다.
    새 행이 추가되어도 기존 행의 우선순위는 그대로다. 해시 동점은 qa_id로 정렬한다.
    """
    if frame.empty:
        return previous
    if "qa_id" not in frame or frame.qa_id.isna().any() or frame.qa_id.eq("").any():
        raise ValueError("최신 QA번호 기반 qa_id가 필요합니다. 전처리를 다시 실행하세요.")
    frame = frame.copy()
    frame["_priority"] = frame.qa_id.map(lambda value: hashlib.md5(value.encode()).hexdigest())
    combined = frame if previous is None else pd.concat([previous, frame], ignore_index=True)
    if len(combined) > limit:
        indices = np.argpartition(combined["_priority"].to_numpy(), limit - 1)[:limit]
        combined = combined.iloc[indices].copy()
    return combined


def _finish_sample(frame):
    """[보조 함수] 표본 추출용 임시 컬럼을 지우고 사용하기 좋은 표로 정리한다.
    
    입력: _priority 컬럼이 있는 표본.
    처리: 표본이 비었는지 확인하고 해시 번호 순서로 정렬한 뒤 _priority를 제거한다.
    출력: 행 번호가 0부터 다시 붙은 표본 표.
    
    표본이 없으면 조용히 진행하지 않고, 원천 자료나 표본 크기를 확인하라는 오류를 낸다."""
    if frame is None or frame.empty:
        raise ValueError("학습 표본이 없습니다. n_build를 줄이거나 학습 데이터 구성을 확인하세요.")
    return frame.sort_values(["_priority", "qa_id"]).drop(columns="_priority").reset_index(drop=True)


def select_model_data(source, config, preprocessing_config=None, template_fixes=None):
    """[노드 04] 캐시 구성·판단 모델 학습·기준 선택·최종 평가용 자료를 따로 고른다.
    
    입력: 전처리 결과(source), 표본 수·seed 등의 config, 컬럼 이름 변경 설정과 교정표.
    교정표 충돌을 먼저 검사하므로 BGE 임베딩이 끝난 뒤에야 잘못된 교정표를 발견하지 않는다.
    처리:
        1. 이름을 바꾼 컬럼도 모델이 아는 기본 이름으로 읽는다.
        2. 원천 학습 자료 T에서 캐시를 만들 n_build개의 행을 qa_id MD5 순서로 고른다.
        3. T에서 캐시 구성에 쓴 문의 문장을 제외하고, 기본적으로 같은 상담도 제외한다.
           그 안에서 판단 모델을 학습할 n_train개의 행을 qa_id MD5 순서로 고른다.
        4. 원천 검증 자료 V는 상담번호 해시로 val과 test에 나눈다.
        5. 모델이 쓸 intent에는 정리된 intent_clean을 연결하고 원래 값은 intent_raw에 남긴다.
    출력 순서:
        model_build_data, model_verifier_train, model_val_data, model_test_data, sample_manifest.
        마지막 항목은 어떤 용도로 몇 행·몇 상담을 골랐는지 기록한 설명서다.
    
    val은 채택 기준을 고르는 연습 시험, test는 마지막에 성능을 재는 최종 시험이다.
    이미 정해진 원천 T/V 구분을 유지하면서 V 안의 두 역할을 분리한다.
    같은 상담이 val과 test에 섞이면 정답을 미리 본 효과가 생겨 평가를 믿기 어려워진다.
    max_eval_rows를 지정하면 평가 행 수를 제한하지만 기본값은 V 전체를 두 역할로 사용한다."""
    if template_fixes is not None:
        validate_template_fixes(template_fixes)
    source = CanonicalSource(source, preprocessing_config)
    n_build, n_train = int(config["n_build"]), int(config["n_train"])
    if min(n_build, n_train) < 1:
        raise ValueError("n_build와 n_train은 양수여야 합니다.")
    rng = np.random.default_rng(config["seed"])
    # 1차 읽기: 원천 T에서 캐시 구성용 표본을 고른다.
    build = None
    for batch in source.iter_batches(columns=MODEL_COLUMNS):
        build = _retain_sample(build, batch.loc[batch["split"].eq("T")], n_build, rng)
    build = _finish_sample(build)
    build_texts = set(build["text"])
    build_consults = set(build["consult_id"])
    # 2차 읽기: 캐시와 겹침을 줄인 학습 표본, V의 검증·테스트를 준비한다.
    train, validations, tests = None, [], []
    for batch in source.iter_batches(columns=MODEL_COLUMNS):
        # 캐시에 있던 문장과 같은 문의는 판단 모델 학습 표본에서 항상 제외한다.
        mask = batch["split"].eq("T") & ~batch["text"].isin(build_texts)
        if config.get("exclude_build_consults", True):
            mask &= ~batch["consult_id"].isin(build_consults)
        train = _retain_sample(train, batch.loc[mask], n_train, rng)
        validation = batch.loc[batch["split"].eq("V")]
        if not validation.empty:
            # 같은 상담의 여러 발화가 val과 test에 나뉘지 않도록 상담 단위로 묶는다.
            buckets = validation["consult_id"].map(lambda value: consultation_bucket(value, 2))
            validations.append(validation.loc[buckets.eq(0)])
            tests.append(validation.loc[buckets.eq(1)])
    train = _finish_sample(train)
    if not validations or not tests:
        raise ValueError("V 검증 데이터가 필요합니다.")
    val, test = pd.concat(validations, ignore_index=True), pd.concat(tests, ignore_index=True)
    limit = config.get("max_eval_rows")
    if limit is not None:
        val = _finish_sample(_retain_sample(None, val, min(int(limit), len(val))))
        test = _finish_sample(_retain_sample(None, test, min(int(limit), len(test))))
    if val.empty or test.empty:
        raise ValueError("상담 해시 분할 후 val 또는 test가 비었습니다. V 상담 수를 늘리세요.")
    frames = [build, train, val, test]
    for frame in frames:
        frame["intent_raw"] = frame["intent"]
        frame["intent"] = frame["intent_clean"]
    # 마지막 안전 확인: 검증과 테스트가 같은 상담을 공유하지 않아야 한다.
    assert set(val["consult_id"]).isdisjoint(test["consult_id"])
    if config.get("exclude_build_consults", True):
        assert set(build["consult_id"]).isdisjoint(train["consult_id"])
    summary = {
        "seed": int(config["seed"]), "label": "intent_clean", "sampling": "qa_id md5 ascending", "preprocessing_rule": "qa-2026-10-08",
        "exclude_build_consults": bool(config.get("exclude_build_consults", True)),
        "max_eval_rows": limit,
        **{name: {"rows": len(frame), "consultations": int(frame["consult_id"].nunique())}
           for name, frame in zip(["cache_build", "verifier_train", "val", "test"], frames)},
    }
    logger.info("모델 입력: %s", summary)
    return (*frames, summary)


def embed_cache_inputs(build, config):
    """[노드 05] 캐시용 문의와 답변 틀을 BGE 숫자 벡터로 바꾼다.
    
    입력: 캐시 구성 표본(build)과 모델 이름·장치·배치 크기 등의 config.
    처리: 문의 text와 답변 틀 reply_tmpl을 각각 encode_texts에 보낸다.
    출력 순서: 문의 벡터(build_question_embeddings), 답변 벡터(build_reply_embeddings).
    
    예: '배송은 언제 와요?'와 '언제 도착하나요?'처럼 의미가 비슷한 문장을 비교할 준비다.
    벡터의 행 순서는 입력 표의 행 순서와 같아야 문의·답변이 뒤바뀌지 않는다.
    같은 내용과 모델 설정의 저장된 임베딩은 재사용하고, 같은 문장은 한 번만 계산한다.
    device가 cuda면 GPU를 사용한다. BGE 자체를 재학습하는 단계는 아니다.
    끝나거나 오류가 나면 encoder 참조를 정리하여 다음 작업의 메모리 부담을 줄인다."""
    try:
        return encode_texts(build["text"], config), encode_texts(build["reply_tmpl"], config)
    finally:
        release_encoder()


def weighted_dbscan(points, norms, eps, min_samples, batch_size=32):
    """[보조 함수] 가까이 모인 문의를 같은 군집 번호로 묶는다.
    
    입력:
        points: 차원을 줄이고 길이를 맞춘 문의 벡터.
        norms: 정규화한 문의 문자열. 같은 norm은 같은 대표 위치로 합쳐 계산한다.
        eps: 이 거리 안에 있으면 이웃이라고 보는 기준.
        min_samples: 중심점이 되기 위해 주변에 있어야 할 최소 문의 개수.
    처리:
        1. 같은 norm은 첫 벡터 하나로 대표시키고, 등장 횟수를 가중치로 기억한다.
        2. cKDTree라는 가까운 점 검색 도구로 eps 안의 이웃을 찾는다.
        3. 이웃의 등장 횟수 합이 충분한 점을 중심점(core)으로 정한다.
        4. 연결된 중심점과 그 주변 점들을 찾아 같은 군집 번호를 붙인다.
        5. 대표 위치의 결과를 원래 행 수에 맞게 펼친다.
    출력: 각 원래 행의 군집 번호 배열. 묶음에 포함되지 않은 점은 -1이다.
    
    중복 문의를 한 개로 줄였어도 등장 횟수를 세므로, 자주 나온 문의의 밀도를 반영한다.
    모든 문의끼리의 거리 표를 한꺼번에 만들지 않고 필요할 때 이웃을 찾아 메모리를 아낀다.
    batch_size는 중심점 여부를 확인할 검색 묶음 크기다."""
    if eps <= 0 or min_samples < 1 or batch_size < 1:
        raise ValueError("DBSCAN eps, min_samples, batch_size는 양수여야 합니다.")
    # 중복 문자열의 첫 위치·원래 행으로 돌아갈 번호·등장 횟수를 각각 기억한다.
    _, first, inverse, weights = np.unique(norms, return_index=True, return_inverse=True, return_counts=True)
    unique_points = np.asarray(points[first], dtype=np.float64)
    tree = cKDTree(unique_points)
    # 같은 문의만으로도 최소 개수를 채운 위치는 이미 중심점 후보가 된다.
    core = weights >= min_samples
    pending = np.flatnonzero(~core)
    for start in range(0, len(pending), batch_size):
        indices = pending[start:start + batch_size]
        neighborhoods = tree.query_ball_point(unique_points[indices], eps)
        for index, neighbors in zip(indices, neighborhoods):
            core[index] = weights[neighbors].sum() >= min_samples
    labels = np.full(len(first), -1, dtype=np.int32)
    cluster = 0
    for seed in range(len(first)):
        if labels[seed] != -1 or not core[seed]:
            continue
        labels[seed] = cluster
        # 조사할 중심점을 줄 세우고, 가까운 이웃을 따라 군집을 넓혀 간다.
        queue = deque([seed])
        while queue:
            current = queue.popleft()
            neighbors = tree.query_ball_point(unique_points[current], eps)
            for neighbor in neighbors:
                if labels[neighbor] == -1:
                    labels[neighbor] = cluster
                    if core[neighbor]:
                        queue.append(neighbor)
        cluster += 1
    # 중복을 합쳐 계산한 군집 번호를 원래 문의 행 순서로 되돌린다.
    return labels[inverse]


def cluster_cache(build, question_vectors, config):
    """[노드 06] 문의를 묶을 설정을 비교하고, 고른 설정으로 전체 캐시 표본을 묶는다.
    
    입력: 캐시 구성 표(build), 문의 벡터(question_vectors), PCA·DBSCAN 설정(config).
    처리:
        1. PCA로 벡터의 많은 숫자를 더 적은 숫자로 압축한다. 기본 목표는 50차원이다.
        2. 벡터 길이를 맞춘 뒤 일부 문의를 뽑아 eps·min_samples 조합을 시험한다.
        3. coverage는 전체 중 군집에 들어간 비율, purity는 군집별 다수 의도와 맞는 비율이다.
        4. 전체 군집 순도가 목표를 넘는 조합 중 coverage가 가장 높은 것을 고른다.
           목표를 넘는 조합이 없으면 시험한 조합 중 coverage가 가장 높은 것을 고른다.
        5. 고른 설정을 캐시 구성 표본 전체에 적용해 cluster 번호를 붙인다.
    출력 순서:
        군집 번호를 붙인 표, PCA 모델, 선택한 설정, 설정별 비교표(dbscan_grid).
    
    예: 비슷한 배송 문의는 한 묶음, 비슷한 환불 문의는 다른 묶음이 되는 것이 목적이다.
    purity 목표는 군집 전체를 합쳐 계산한 값이며, 각 군집이 모두 목표를 넘는다는 뜻은 아니다.
    조건에 맞는 군집이 2개 미만이면 다음 검색이 어려우므로 오류로 설정 조정을 안내한다.
    PCA와 DBSCAN 계산은 CPU에서 수행한다."""
    if len(build) != len(question_vectors):
        raise ValueError("캐시 구성 데이터와 임베딩의 행 수가 다릅니다.")
    components = min(int(config["pca_dim"]), *question_vectors.shape)
    if components < 1:
        raise ValueError("PCA 입력이 비어 있습니다.")
    pca = PCA(n_components=components, random_state=config["seed"], svd_solver="randomized")
    # PCA 압축 뒤 벡터 길이를 맞춰 거리 기준으로 비교하기 쉽게 만든다.
    reduced = normalize(pca.fit_transform(question_vectors)).astype(np.float32)
    rng = np.random.default_rng(config["seed"])
    tune = rng.choice(len(build), size=min(int(config["n_tune"]), len(build)), replace=False)
    norms, intents = build["norm"].to_numpy(), build["intent"].to_numpy()
    grid = []
    for eps in config["eps_grid"]:
        for minimum in config["min_samples_grid"]:
            labels = weighted_dbscan(reduced[tune], norms[tune], eps, minimum, config["neighbor_batch_size"])
            clusters, coverage, purity = cluster_quality(labels, intents[tune])
            grid.append({"eps": float(eps), "min_samples": int(minimum), "clusters": int(clusters),
                         "coverage": float(coverage), "purity": float(purity)})
            logger.info("DBSCAN eps=%s min_samples=%s: 군집 %s, 포함 %.1f%%, 순도 %.1f%%", eps, minimum, clusters, coverage * 100, purity * 100)
    grid = pd.DataFrame(grid)
    # 순도 목표를 만족하는 설정이 우선이며, 그 안에서 포함 비율이 큰 설정을 고른다.
    eligible = grid.loc[grid["purity"].ge(config["min_purity"])]
    best = (eligible if not eligible.empty else grid).sort_values("coverage", ascending=False, kind="stable").iloc[0]
    # 설정 시험에 쓴 일부 자료가 아니라, 캐시 구성 자료 전체에 최종 설정을 적용한다.
    labels = weighted_dbscan(reduced, norms, float(best["eps"]), int(best["min_samples"]), config["neighbor_batch_size"])
    clustered = build.assign(cluster=labels)
    if len(set(labels) - {-1}) < 2:
        raise ValueError("캐시 군집이 2개 미만입니다. 표본 수나 DBSCAN 설정을 조정하세요.")
    selected = {"eps": float(best["eps"]), "min_samples": int(best["min_samples"]), "pca_dim": components,
                "tune_purity_target_met": not eligible.empty}
    return clustered, pca, selected, grid


def build_semantic_cache(clustered, question_vectors, reply_vectors):
    """[노드 07] 문의 묶음마다 대표 문의와 기존 답변을 골라 캐시를 만든다.
    
    입력: 군집 번호가 있는 표와 행 순서가 같은 문의·답변 벡터.
    처리:
        1. build_cache가 -1인 노이즈를 제외하고 군집별 대표 문의를 고른다.
        2. 군집 평균 문의 벡터와의 내적 점수가 가장 높은 기존 문의를 대표로 쓴다.
        3. 답변 틀 벡터의 중심과 가까운 기존 답변에서 서로 다른 문구를 최대 2개 고른다.
        4. 군집의 다수 의도·카테고리, 크기, 순도 같은 정보를 함께 담는다.
        5. 대표 문의의 원래 벡터를 뽑아 이후 검색용으로 제공한다.
    출력: 대표 문의·답변 표(cache_entries_raw)와 검색용 대표 벡터(cache_vectors).
    
    예: 비슷한 배송 문의 100개를 대표 문의 하나와 기존 답변 문구로 모아 두는 것이다.
    답변을 새로 생성하는 모델이 아니라, 데이터에 있던 답변을 골라 저장한다.
    답변이 없는 군집에는 빈 답변 문구가 들어갈 수 있다."""
    if not (len(clustered) == len(question_vectors) == len(reply_vectors)):
        raise ValueError("캐시 데이터와 문의·답장 임베딩의 행 수가 다릅니다.")
    cache = build_cache(clustered.reset_index(drop=True), question_vectors, reply_vectors)
    # 대표 문의의 원래 BGE 벡터를 쓴다. 군집화에 썼던 PCA 벡터와 용도가 다르다.
    vectors = np.asarray(question_vectors[cache["rep_idx"].to_numpy()], dtype=np.float32)
    return cache, vectors


def validate_template_fixes(fixes):
    """같은 원문에는 한 가지 교정만 허용한다. 군집 번호는 재학습마다 바뀌므로 기준으로 쓰지 않는다.
    표본 선택·웹 예약 단계에서도 이 검사를 사용해 임베딩 전에 충돌을 발견한다.
    같은 수정이 여러 행에 있으면 하나로 취급하며, 내용이 다르면 파일을 고치도록 안내한다."""
    if not {"원문", "수정"}.issubset(fixes.columns):
        raise ValueError("template_fixes.csv에는 원문·수정 컬럼이 필요합니다.")
    manual = {}
    for original, corrected in zip(fixes["원문"], fixes["수정"]):
        if not isinstance(original, str) or not isinstance(corrected, str) or not original.strip():
            continue
        key, value = original.strip(), corrected.strip()
        if key in manual and manual[key] != value:
            raise ValueError(f"같은 원문에 서로 다른 교정이 있습니다: {key[:60]}. data/01_raw/template_fixes.csv의 수정 값을 하나로 맞춰주세요.")
        manual[key] = value
    return manual


def correct_cache_templates(cache, fixes):
    """[노드 08] 대표 답변 문구를 다듬고 적용한 변경을 기록한다.
    
    입력: 대표 답변 캐시(cache)와 군집·추천 번호·원문·수정을 적은 교정표(fixes).
    처리:
        1. reply1과 reply2의 기존 값을 각각 *_raw 컬럼에 남긴다.
        2. 군집 번호가 바뀌어도 원문이 현재 문구와 같을 때만 수동 수정을 적용한다.
        3. 해당 수동 수정이 없으면 template_rules.clean의 맞춤법·띄어쓰기 규칙을 적용한다.
        4. 바뀐 문구의 원문과 수정문을 변경 기록에 넣는다.
    출력: 다듬은 캐시(cache_entries)와 변경 기록 표(template_changes).
    
    예: '되요'를 '돼요'로 바꾸거나, 교정표에 적은 정확한 문구를 적용한다.
    원문이 다르면 수동 교정을 적용하지 않는다. <삭제>는 해당 추천 문구를 비운다.
    문장을 다듬는 작업이며, 가격·배송일 같은 사실이 맞는지 판단하는 작업은 별도다."""
    cache = cache.copy()
    # 군집 번호는 재군집화 때 바뀐다. 교정은 동일한 원문에 연결한다.
    manual = validate_template_fixes(fixes)
    changes = []
    for number in (1, 2):
        column = f"reply{number}"
        cache[f"{column}_raw"] = cache[column]
        corrected = []
        for cluster, text in zip(cache["cluster"], cache[column]):
            override = manual.get(text.strip()) if text else None
            # 정확히 같은 원문에만 교정하며 <삭제>는 추천에서 제외한다.
            value = ("" if override.strip() == "<삭제>" else override) if override is not None else clean(text)
            corrected.append(value)
            if value != text:
                changes.append({"cluster": int(cluster), "reply_number": number, "original": text, "corrected": value})
        cache[column] = corrected
    return cache, pd.DataFrame(changes, columns=["cluster", "reply_number", "original", "corrected"])
