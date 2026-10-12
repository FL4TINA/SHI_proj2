"""04 성능 평가: 재사용 채택 기준을 정하고 처음 보는 시험 자료로 확인한다.

val은 기준을 정할 때 보는 검증 자료, test는 마지막 성능 보고에 쓰는 자료다.
threshold(임계값)는 '점수가 이 값 이상이면 채택한다'는 통과선이다.
적중률(hit_rate)은 전체 문의 중 캐시를 채택한 비율이다.
정밀도(precision)는 채택한 문의 중 의도 이름표가 맞는 비율이다.
예: 100개 문의 중 20개를 채택하고 그중 19개의 의도가 맞으면 적중률 20%, 정밀도 95%다.
이 프로젝트의 정밀도는 의도 일치 기준이며, 답변 사실의 정확성을 사람에게 평가받은 값은 아니다."""

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, roc_auc_score
from ml_pipeline.modeling.thresholds import threshold_curve, exact_threshold, display_curve


def _scores(scored, cache, method):
    """[보조 함수] 비교할 판단 방법에 맞는 점수 배열을 골라 준다.
    
    입력: 점수가 있는 문의 표, 캐시 표, 방법 이름(method).
    처리·출력:
        lightgbm: 학습된 모델 점수 p를 사용한다.
        similarity: 대표 문의와의 유사도 sim만 사용한다.
        purity: 군집 순도가 0.9 이상이면 sim을 쓰고, 아니면 -1로 만들어 채택에서 제외한다.
    
    순도 0.9는 그 군집 문의의 90%가 대표 의도와 같다는 뜻이다.
    여기서 purity 방법의 0.9는 코드에 정해져 있으며, 군집 설정의 min_purity와 다른 기준이다.
    새로운 모델을 학습하는 함수가 아니라 평가할 점수 종류를 선택하는 함수다."""
    if method == "lightgbm":
        return scored["p"].to_numpy()
    if method == "similarity":
        return scored["sim"].to_numpy()
    purity = cache["purity"].to_numpy()[scored["cache_row"].to_numpy()]
    return np.where(purity >= 0.9, scored["sim"].to_numpy(), -1.0)


def select_cache_threshold(val_scored, cache, config):
    """[노드 12] 검증 자료에서 목표 의도 일치율을 만족하는 채택 기준을 고른다.
    
    입력: 모델 점수를 붙인 val_scored, 캐시, 목표 정밀도 등 config.
    처리:
        1. 유사도만 사용, 군집 순도 조건 사용, LightGBM 사용의 세 방법을 비교한다.
        2. 방법별로 여러 통과선을 적용해 적중률·정밀도 곡선을 만든다.
        3. 목표 정밀도 이상인 통과선 중 가장 많은 문의를 채택하는 것을 고른다.
           적중률이 같으면 더 낮은 통과선을 고른다.
        4. 목표를 만족하는 기준이 없으면 threshold=None으로 기록하여 채택을 막는다.
    출력: 방법별 선택 기준(thresholds)과 모든 시험 기준의 성능표(val_curves).
    
    예: 목표가 95%라면 검증 의도 일치율 95% 이상인 기준 중 가장 넓게 채택하는 기준을 쓴다.
    LightGBM은 실제 점수 경계에서 고른다. 0.01 눈금은 화면용 곡선에만 쓴다.
    나머지 참고 방법은 후보 유사도부터 0.005 간격으로 시험한다.
    val에서 95%를 달성했어도 test나 새 서비스 문의에서 같은 성능이 보장되지는 않는다.
    최종 시험지인 test를 보고 이 기준을 바꾸지 않는다."""
    if val_scored.empty:
        raise ValueError("기준값 선택용 val 데이터가 없습니다.")
    chosen, curves = {}, []
    for method in ("similarity", "purity", "lightgbm"):
        grid = np.round(np.arange(0, 1.0001, 0.01), 2) if method == "lightgbm" else np.round(np.arange(config["candidate_similarity"] if config["candidate_similarity"] is not None else 0., 1.0001, 0.005), 3)
        scores = _scores(val_scored, cache, method)
        curve = threshold_curve(val_scored, scores, grid)
        # 목표 의도 일치율을 못 넘는 통과선은 후보에서 뺀다.
        eligible = curve.loc[curve["precision"].ge(config["target_precision"]) & curve["hits"].ge(config.get("min_val_hits", 1))]
        best = eligible.sort_values(["hit_rate", "threshold"], ascending=[False, True]).iloc[0] if not eligible.empty else None
        if method == 'lightgbm':
            best = exact_threshold(val_scored, scores, config['target_precision'], config.get('min_val_hits', 1))
            curve = display_curve(val_scored, scores, grid, best)
        # 가능한 기준이 하나도 없으면 None을 저장한다. 최종 평가에서 채택을 막는다.
        chosen[method] = {
            "threshold": float(best["threshold"]) if best is not None else None,
            "achievable_on_val": best is not None,
            "val_hit_rate": float(best["hit_rate"]) if best is not None else 0.0,
            "val_precision": float(best["precision"]) if best is not None else None,
            "val_hits": int(best["hits"]) if best is not None else 0,
            "val_ap": float(average_precision_score(val_scored.loc[val_scored["keep"], "y"], _scores(val_scored, cache, method)[val_scored["keep"]])) if val_scored.loc[val_scored["keep"], "y"].nunique() == 2 else None,
            "ap_scope": "all_queries" if config["candidate_similarity"] is None else "filtered_candidates",
        }
        curves.append(curve.assign(method=method))
    import hashlib
    raw_columns = [name for name in ('consult_id','seq','text','category','intent') if name in val_scored]
    validation_fingerprint = hashlib.sha256(pd.util.hash_pandas_object(val_scored[raw_columns], index=False).to_numpy().tobytes()).hexdigest() if raw_columns else None
    chosen['lightgbm']['evaluation_dataset_sha256'] = validation_fingerprint
    metadata = {"target_precision": float(config["target_precision"]),
                "candidate_similarity": config["candidate_similarity"], "selection_split": "val", "methods": chosen}
    return metadata, pd.concat(curves, ignore_index=True)


def build_backend_simulation(val_scored, thresholds, verifier_metadata):
    """[백엔드 전달 노드] 시뮬레이션 화면용 곡선을 실제 validation 점수로 만든다.
    입력: 문의 점수·정답, 이미 선정한 기준, 실제 모델 학습 기록.
    출력: 6열 CSV와 해석/모델 근거 JSON. 새로운 기준을 선정하거나 모델을 배포하지 않는다.
    accuracy는 추천의 인텐트 정밀도다. LLM 비율은 미적중을 LLM에 보낸다는 가정이며 실측이 아니다.
    고객 원문이나 답장 틀은 이 보고서에 넣지 않는다.
    """
    if thresholds.get('selection_split') != 'val':
        raise ValueError('시뮬레이션은 validation에서 선정한 모델 기준을 사용합니다.')
    selected = thresholds['methods']['lightgbm']
    threshold = selected.get('threshold')
    curve = display_curve(val_scored, val_scored['p'].to_numpy(),
                          np.round(np.arange(.50, .9501, .01), 2),
                          None if threshold is None else {'threshold': threshold})
    # 정밀도 결측×0으로 NaN이 되지 않도록 추천 0건의 정답 수만 0으로 센다.
    correct = np.rint(curve['precision'].fillna(0) * curve['hits'])
    csv = pd.DataFrame({'threshold': curve['threshold'], 'hit_rate': curve['hit_rate'],
                        'accuracy': curve['precision'], 'correct_per_100': correct / len(val_scored) * 100,
                        'wrong_per_100': (curve['hits'] - correct) / len(val_scored) * 100,
                        'llm_per_100': (1 - curve['hit_rate']) * 100})
    metadata = {'evaluation_split': 'val', 'queries': len(val_scored),
                'model': 'lightgbm', 'trained_at': verifier_metadata.get('trained_at'),
                'core_version': verifier_metadata.get('core_version'),
                'embedding_model': verifier_metadata.get('embedding_model'),
                'embedding_revision': verifier_metadata.get('embedding_revision'),
                'feature_count': verifier_metadata.get('feature_count'),
                'selected_threshold': threshold, 'similarity_filter': thresholds['candidate_similarity'],
                'evaluation_dataset_sha256': selected.get('evaluation_dataset_sha256'),
                'precision_basis': 'intent agreement, not human-rated reply correctness',
                'llm_calls_measured': False, 'context_filter_applied': False,
                'threshold_source': 'data/06_models/thresholds.json; deployed model uses its own thresholds.json'}
    return {'validation_threshold_curve_all.csv': csv, 'simulation_metadata.json': metadata}


def evaluate_cache_verifier(test_scored, cache, thresholds, verifier_metadata):
    """[노드 13] 고른 기준을 최종 시험 자료에 적용해 전체·방법별·카테고리별 성능을 남긴다.
    
    입력: test_scored, 캐시, val에서 고른 thresholds, 모델 학습 내역.
    처리:
        1. 선택한 통과선을 그대로 적용해 방법별 채택 건수·적중률·의도 일치율을 계산한다.
        2. 선택 기준이 없는 방법은 아무 문의도 채택하지 않는다.
        3. 후보 안에서 LightGBM 점수의 AP와 ROC AUC를 계산한다.
           AP는 맞는 후보를 높은 순서에 놓는 성능, ROC AUC는 맞는/틀린 후보를 구별하는 성능이다.
           정답이 한 종류뿐이면 두 점수를 계산하지 않고 None으로 둔다.
        4. LightGBM의 결과를 카테고리별로도 나누어 계산한다.
    출력 순서:
        전체 평가 요약(test_metrics), 방법 비교(test_comparison), 카테고리별 표(test_category_rates).
    
    기본 저장 위치는 data/08_reporting/이며 EDA 화면에서도 이 보고서를 읽는다.
    적중률은 전체 테스트 문의 기준이고, AP·ROC AUC는 keep=True 후보에 한정된 값이다.
    새 기준을 고르거나 모델을 다시 학습하지 않고 이미 정한 판단의 성능을 확인한다.
    의도 이름표의 일치가 실제 답변 내용의 정확성을 대신할 수는 없으므로 별도 답변 평가가 필요하다."""
    if test_scored.empty:
        raise ValueError("최종 평가용 test 데이터가 없습니다.")
    correct, keep = test_scored["y"].to_numpy(), test_scored["keep"].to_numpy()
    comparison, lightgbm_hit = [], np.zeros(len(test_scored), dtype=bool)
    for method, selected in thresholds["methods"].items():
        threshold = selected["threshold"]
        # val에서 이미 정한 통과선을 적용한다. test를 보고 새 통과선을 고르지 않는다.
        hit = keep & (_scores(test_scored, cache, method) >= threshold) if threshold is not None else np.zeros(len(test_scored), bool)
        row = {"method": method, "threshold": threshold, "hits": int(hit.sum()),
               "hit_rate": float(hit.mean()), "precision": float(correct[hit].mean()) if hit.any() else None,
               "achievable_on_val": selected["achievable_on_val"]}
        comparison.append(row)
        if method == "lightgbm":
            lightgbm_hit = hit
    # AP·ROC AUC의 범위는 유사도 조건을 넘은 후보 문의들이다.
    candidate_y, candidate_p = correct[keep], test_scored.loc[keep, "p"].to_numpy()
    binary = len(np.unique(candidate_y)) == 2
    metrics = {
        "evaluation_split": "test", "rows": len(test_scored), "candidates": int(keep.sum()),
        "label": "intent_clean", "feature_count": verifier_metadata["feature_count"],
        "target_precision": thresholds["target_precision"],
        "lightgbm": next(row for row in comparison if row["method"] == "lightgbm"),
        "candidate_ap": float(average_precision_score(candidate_y, candidate_p)) if binary else None,
        "candidate_roc_auc": float(roc_auc_score(candidate_y, candidate_p)) if binary else None,
        "precision_basis": "query intent_clean equals cache majority intent; not human-rated reply correctness",
    }
    rows = []
    # 업종별로 어느 곳에서 채택률·의도 일치율이 낮은지 확인할 표를 만든다.
    for category, indices in test_scored.groupby("category", sort=True).indices.items():
        hits = lightgbm_hit[indices]
        rows.append({"category": category, "queries": len(indices), "hits": int(hits.sum()),
                     "hit_rate": float(hits.mean()), "precision": float(correct[indices][hits].mean()) if hits.any() else None})
    return metrics, pd.DataFrame(comparison), pd.DataFrame(rows)
