"""보고서 3절: 같은 후보·33개 특징으로 모델을 비교하고 특징을 빼 보는 실험.
튜닝 함수는 test를 아예 받지 않는다. 연구용 모델을 바꿔도 서비스용 verifier_model은 보존한다."""
import json
import logging
from functools import partial
import pickle
from time import perf_counter

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score
from xgboost import XGBClassifier
from catboost import CatBoostClassifier
from sklearn.model_selection import ParameterSampler
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from ml_pipeline.composite_models import SoftVotingClassifier, CascadeClassifier
from ml_pipeline.features import FEATURES
from ml_pipeline.pipelines.cache_building.nodes import consultation_bucket
from ml_pipeline.pipelines.evaluation.nodes import threshold_curve

logger = logging.getLogger(__name__)
# 보고서의 네 묶음이다. 어느 재료를 빼면 성능이 바뀌는지 같은 조건에서 비교한다.
FEATURE_GROUPS = {"similarity": FEATURES[:2], "cluster": FEATURES[2:7], "surface": FEATURES[7:15], "words": FEATURES[15:]}


def choose_threshold(frame, scores, target, similarity=False, candidate_similarity=.8, min_hits=1):
    """val에서 목표 정밀도를 넘는 통과선 중 적중률이 가장 큰 것을 고른다.
    없으면 None을 반환하여 실제 평가에서 아무 문의도 채택하지 않게 한다."""
    grid = np.round(np.arange(candidate_similarity if candidate_similarity is not None else 0., 1.0001, .005), 3) if similarity else np.round(np.arange(0, 1.0001, .01), 2)
    curve = threshold_curve(frame, scores, grid)
    eligible = curve.loc[curve["precision"].ge(target) & curve["hits"].ge(min_hits)]
    row = eligible.sort_values(["hit_rate", "threshold"], ascending=[False, True]).iloc[0] if len(eligible) else None
    return {"threshold": float(row["threshold"]) if row is not None else None,
            "val_hit_rate": float(row["hit_rate"]) if row is not None else 0.0,
            "val_precision": float(row["precision"]) if row is not None else None,
            "achievable_on_val": row is not None}, curve


def predict_rows(model, frame, names):
    """모든 문의 행을 유지하면서 후보 행에만 모델 점수를 채운다.
    적중률의 분모가 전체 문의 수이므로 후보 아닌 행을 삭제하지 않는다."""
    scores = np.zeros(len(frame), dtype=np.float64)
    keep = frame["keep"].to_numpy(dtype=bool)
    if keep.any():
        subset = frame.loc[keep, names]
        scores[keep] = model.predict_scores(subset) if hasattr(model, "predict_scores") else model.predict_proba(subset)[:, 1]
    return scores


def fit_trial(kind, training, names, parameters, verifier):
    """모든 단일 모델을 같은 T 내부 약 90%로 학습하여 자료 수를 맞춘다.
    나머지 약 10%는 부스팅 모델의 조기 종료에만 쓴다. 상담 단위로 나누며 val/test를 섞지 않는다."""
    inner = training["consult_id"].map(lambda value: consultation_bucket(value, 10)).eq(0)
    if training.loc[~inner].empty or training.loc[~inner, "y"].nunique() != 2:
        raise ValueError("공통 학습 자료에 정답·오답이 모두 필요합니다.")
    fitting = training.loc[~inner]
    if kind == "logistic":
        model = make_pipeline(StandardScaler(), LogisticRegression(max_iter=3000, random_state=verifier["seed"], **parameters))
        model.fit(fitting[names], fitting["y"])
    elif kind == "random_forest":
        model = RandomForestClassifier(random_state=verifier["seed"], n_jobs=verifier["n_jobs"], **parameters)
        model.fit(fitting[names], fitting["y"])
    elif kind in {"xgboost", "catboost"}:
        # 두 모델도 같은 상담 90%로 공부하고, T 내부 10%로 멈출 시점을 정한다.
        checking = training.loc[inner]
        if checking.empty or checking["y"].nunique() != 2:
            raise ValueError("부스팅 점검 자료에 정답·오답이 모두 필요합니다.")
        if kind == "xgboost":
            model = XGBClassifier(**parameters, objective="binary:logistic", eval_metric="aucpr",
                                  tree_method="hist", device="cpu", random_state=verifier["seed"],
                                  n_jobs=verifier["n_jobs"], early_stopping_rounds=verifier["early_stopping_rounds"])
            model.fit(fitting[names], fitting["y"], eval_set=[(checking[names], checking["y"])], verbose=False)
        else:
            model = CatBoostClassifier(**parameters, loss_function="Logloss", eval_metric="PRAUC",
                                       task_type="CPU", random_seed=verifier["seed"], thread_count=verifier["n_jobs"],
                                       allow_writing_files=False, verbose=False)
            model.fit(fitting[names], fitting["y"], eval_set=(checking[names], checking["y"]),
                      early_stopping_rounds=verifier["early_stopping_rounds"], verbose=False)
    elif kind == "lightgbm_tuned":
        inner = training["consult_id"].map(lambda value: consultation_bucket(value, 10)).eq(0)
        for subset in (training.loc[~inner], training.loc[inner]):
            if subset.empty or subset["y"].nunique() != 2:
                raise ValueError("LGB 내부 학습/점검 자료에 정답·오답이 모두 필요합니다.")
        model = lgb.LGBMClassifier(**parameters, subsample=verifier["subsample"], subsample_freq=1,
                                   metric="average_precision", random_state=verifier["seed"], n_jobs=verifier["n_jobs"], verbose=-1)
        model.fit(training.loc[~inner, names], training.loc[~inner, "y"],
                  eval_set=[(training.loc[inner, names], training.loc[inner, "y"])],
                  callbacks=[lgb.early_stopping(verifier["early_stopping_rounds"], verbose=False)])
    else:
        raise ValueError(f"지원하지 않는 비교 모델: {kind}")
    return model


def tune_composite_models(models, val, target, config):
    """두/세 모델 결합과 1차→2차 구조를 val에서 선택한다. test는 입력으로 받지 않는다.
    이미 학습한 모델의 val 점수를 재사용해 탐색 계산을 줄인다. 최종 추론은 실제 부품을 호출한다."""
    choose = partial(choose_threshold, min_hits=config.get("min_val_hits",1))
    added, selections, trials, curves = {}, {}, [], []
    scores = {name: predict_rows(models[name], val, FEATURES) for name in ("logistic", "random_forest", "lightgbm_tuned")}
    weights = config.get("voting_lgb_weights", [.25, .5, .75])
    if not weights or any(type(value) not in (int, float) or not 0 < value < 1 for value in weights):
        raise ValueError("앙상블 LGB 가중치는 0과 1 사이여야 합니다.")
    keep = val["keep"].to_numpy(dtype=bool)
    for name, members in (("voting_lr_lgb", ["logistic", "lightgbm_tuned"]),
                          ("voting_lr_rf_lgb", ["logistic", "random_forest", "lightgbm_tuned"])):
        best = None
        for index, weight in enumerate(weights, 1):
            shares = [(1 - weight) / (len(members) - 1)] * (len(members) - 1) + [weight]
            probabilities = sum(part * scores[member] for part, member in zip(shares, members))
            selected, curve = choose(val, probabilities, target)
            parameters = {"members": members, "weights": shares}
            trials.append({"model": name, "trial": index, "parameters": json.dumps(parameters), **selected})
            if best is None or selected["val_hit_rate"] > best["val_hit_rate"]:
                best = {**selected, "features": FEATURES, "parameters": parameters, "fit_seconds": 0., "architecture": "soft_voting"}
                winner = SoftVotingClassifier([models[member] for member in members], shares)
                winner_curve = curve
        added[name], selections[name] = winner, best
        curves.append(winner_curve.assign(model=name))
    boundaries = config.get("cascade_boundaries", [[.05, .8], [.1, .9], [.2, .95]])
    if not boundaries:
        raise ValueError("캐스케이드 경계 후보가 필요합니다.")
    for name, first in (("cascade_lr_lgb", "logistic"), ("cascade_rf_lgb", "random_forest")):
        best, best_key = None, None
        for index, (reject, accept) in enumerate(boundaries, 1):
            wrapper = CascadeClassifier(models[first], models["lightgbm_tuned"], reject, accept)
            first_scores = scores[first]
            middle = keep & (first_scores >= reject) & (first_scores <= accept)
            combined = np.where(first_scores < reject, -1., first_scores)
            combined[middle] = scores["lightgbm_tuned"][middle]
            selected, curve = choose(val, combined, target)
            fraction = float(middle.sum() / keep.sum()) if keep.any() else 0.
            parameters = {"first": first, "second": "lightgbm_tuned", "reject_below": reject, "accept_above": accept}
            trials.append({"model": name, "trial": index, "parameters": json.dumps(parameters), "val_stage2_fraction": fraction, **selected})
            # val 적중률이 같으면 2차 호출이 적은 구조를 선택한다. test 점수로 다시 고르지 않는다.
            key = (selected["val_hit_rate"], -fraction)
            if best_key is None or key > best_key:
                best_key = key
                best = {**selected, "features": FEATURES, "parameters": parameters, "fit_seconds": 0., "architecture": "cascade", "val_stage2_fraction": fraction}
                winner, winner_curve = wrapper, curve
        added[name], selections[name] = winner, best
        curves.append(winner_curve.assign(model=name))
    return added, selections, trials, curves


def tune_comparison_models(train, val, base_model, config, verifier):
    """[비교 학습 노드] LR·RF·XGBoost·CatBoost·LightGBM을 같은 자료로 학습하고 val로 선택한다.
    입력: T 후보, val 후보, 기존 LGB, 탐색 설정. test는 입력에 없다.
    출력: 선택된 연구 모델, 기준/특징/설정 기록, 전체 튜닝표, val 곡선.
    같은 33개 특징을 사용하고 의도 라벨은 정답 y로만 쓴다.
    이어서 선택된 LGB의 특징 네 묶음을 하나씩 빼서 다시 학습한다.
    기존 서비스 모델은 자동 교체하지 않는다."""
    choose = partial(choose_threshold, min_hits=verifier.get("min_val_hits",200))
    training = train.loc[train["keep"]].reset_index(drop=True)
    if training.empty or training["y"].nunique() != 2 or val.empty:
        raise ValueError("모델 비교용 T 후보에 정답·오답과 별도 val 문의가 필요합니다.")
    if list(base_model.feature_name_) != FEATURES:
        raise ValueError("기존 LGB 특징 순서와 비교 특징 순서가 다릅니다.")
    for frame in (training, val.loc[val["keep"]]):
        if not np.isfinite(frame[FEATURES].to_numpy(dtype=float)).all():
            raise ValueError("학습 후보의 33개 특징에 결측/무한 값이 있습니다.")
    base_parameters = {name: base_model.get_params()[name] for name in ("n_estimators", "learning_rate", "num_leaves", "min_child_samples", "colsample_bytree")}
    base_parameters["reg_lambda"] = base_model.get_params().get("reg_lambda", 0.0)
    models, selections, trials, curves = {"lightgbm_base": base_model}, {}, [], []
    target = verifier["target_precision"]
    selections["similarity"], curve = choose(val, val["sim"].to_numpy(), target, True, verifier["candidate_similarity"])
    selections["similarity"].update(fit_seconds=0.)
    curves.append(curve.assign(model="similarity"))
    selections["lightgbm_base"], curve = choose(val, predict_rows(base_model, val, FEATURES), target)
    selections["lightgbm_base"].update(features=FEATURES, parameters=base_parameters, fit_seconds=getattr(base_model, "_shi_fit_seconds", None))
    curves.append(curve.assign(model="lightgbm_base"))
    searches = {
        "logistic": [{"C": value} for value in config["logistic_c"]],
        "random_forest": [{"n_estimators": config["forest_trees"], "min_samples_leaf": leaf, "max_features": features}
                          for leaf in config["forest_min_leaf"] for features in config["forest_max_features"]],
        "xgboost": [{"n_estimators": verifier["n_estimators"], **parameters} for parameters in ParameterSampler(
            config.get("xgboost_space", {"max_depth": [4, 6], "learning_rate": [.05, .1], "reg_lambda": [1., 5.]}),
            n_iter=config.get("xgboost_trials", 4), random_state=verifier["seed"])],
        "catboost": [{"iterations": verifier["n_estimators"], **parameters} for parameters in ParameterSampler(
            config.get("catboost_space", {"depth": [4, 6], "learning_rate": [.05, .1], "l2_leaf_reg": [3., 5.]}),
            n_iter=config.get("catboost_trials", 4), random_state=verifier["seed"])],
        "lightgbm_tuned": [{**base_parameters, **parameters} for parameters in ParameterSampler(config["lightgbm_space"], n_iter=config["lightgbm_trials"], random_state=verifier["seed"])],
    }
    with threadpool_limits(limits=verifier["n_jobs"]):
        for kind, search in searches.items():
            if not search:
                raise ValueError(f"{kind} 탐색 조합이 비어 있습니다.")
            # 튜닝 LGB가 기존 설정보다 나쁘면 기존 모델을 연구 비교의 기준으로 유지한다.
            best = dict(selections["lightgbm_base"]) if kind == "lightgbm_tuned" else None
            winner = base_model if best else None
            for index, parameters in enumerate(search, 1):
                started = perf_counter()
                model = fit_trial(kind, training, FEATURES, parameters, verifier)
                seconds = perf_counter() - started
                selected, _ = choose(val, predict_rows(model, val, FEATURES), target)
                selected.update(features=FEATURES, parameters=parameters, fit_seconds=seconds)
                trials.append({"model": kind, "trial": index, "parameters": json.dumps(parameters, sort_keys=True),
                               **{key: selected[key] for key in ("threshold", "val_hit_rate", "val_precision", "achievable_on_val", "fit_seconds")}})
                logger.info("모델 비교 %s %s/%s: val 적중률 %.2f%%", kind, index, len(search), selected["val_hit_rate"] * 100)
                if best is None or selected["val_hit_rate"] > best["val_hit_rate"]:
                    best, winner = selected, model
            models[kind], selections[kind] = winner, best
            _, curve = choose(val, predict_rows(winner, val, FEATURES), target)
            curves.append(curve.assign(model=kind))
        if config.get("composites", True):
            added, selected, extra_trials, extra_curves = tune_composite_models(models, val, target, {**config,"min_val_hits":verifier.get("min_val_hits",200)})
            models.update(added); selections.update(selected); trials.extend(extra_trials); curves.extend(extra_curves)
        # 특징 제거도 val에서만 통과선을 고른다. test에서는 이미 고른 것을 적용한다.
        for group, removed in (FEATURE_GROUPS.items() if config.get("run_ablation", True) else []):
            names = [name for name in FEATURES if name not in removed]
            parameters = selections["lightgbm_tuned"]["parameters"]
            started = perf_counter()
            model = fit_trial("lightgbm_tuned", training, names, parameters, verifier)
            selected, curve = choose(val, predict_rows(model, val, names), target)
            selected.update(features=names, parameters=parameters, fit_seconds=perf_counter() - started)
            models[f"without_{group}"], selections[f"without_{group}"] = model, selected
            curves.append(curve.assign(model=f"without_{group}"))
    # AP는 채택선과 무관한 순위 지표다. 선택을 끝낸 모델로 val 후보에서 따로 계산한다.
    val_keep = val["keep"].to_numpy(dtype=bool)
    for name, selected in selections.items():
        scores = val["sim"].to_numpy() if name == "similarity" else predict_rows(models[name], val, selected["features"])
        selected["val_candidate_ap"] = float(average_precision_score(val.loc[val_keep, "y"], scores[val_keep])) if val.loc[val_keep, "y"].nunique() == 2 else None
    metadata = {"selection_split": "val", "early_stopping_split": "T consultations md5 % 10 == 0", "training_candidates": len(training),
                "target_precision": float(target), "training_split": "T consultations md5 % 10 != 0 for every classifier", "service_model": "lightgbm_base", "prediction_timing_scope": "feature-ready batch prediction; excludes BGE/retrieval and reporting", "configuration": config, "verifier_configuration": verifier, "models": selections}
    return models, metadata, pd.DataFrame(trials), pd.concat(curves, ignore_index=True)


def measure_model(frame, scores, selection):
    """선택한 통과선을 test에 그대로 적용한다. AP/AUC는 후보 안에서, 적중률은 전체에서 잰다."""
    keep, y = frame["keep"].to_numpy(dtype=bool), frame["y"].to_numpy()
    threshold = selection["threshold"]
    hit = keep & (scores >= threshold) if threshold is not None else np.zeros(len(frame), dtype=bool)
    binary = len(np.unique(y[keep])) == 2
    # 혼동행렬은 캐시 후보 안에서 계산한다. 후보 아닌 문의는 적중률 분모에만 남긴다.
    tp = int((hit & (y == 1)).sum())
    fp = int((hit & (y == 0)).sum())
    fn = int((keep & ~hit & (y == 1)).sum())
    tn = int((keep & ~hit & (y == 0)).sum())
    count = int(keep.sum())
    return {"threshold": threshold, "fit_seconds": selection.get("fit_seconds", 0. if selection.get("architecture") == "baseline" else None),
            "val_candidate_ap": selection.get("val_candidate_ap"),
            "candidate_accuracy": (tp + tn) / count if count else None,
            "candidate_precision": tp / (tp + fp) if tp + fp else None,
            "candidate_recall": tp / (tp + fn) if tp + fn else None,
            "candidate_f1": 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else None,
            "tp": tp, "fp": fp, "fn": fn, "tn": tn, "candidate_count": count,
            "hits": int(hit.sum()), "hit_rate": float(hit.mean()),
            "precision": float(y[hit].mean()) if hit.any() else None,
            "candidate_ap": float(average_precision_score(y[keep], scores[keep])) if binary else None,
            "candidate_roc_auc": float(roc_auc_score(y[keep], scores[keep])) if binary else None,
            "val_hit_rate": selection["val_hit_rate"], "val_precision": selection["val_precision"],
            "meets_target_on_test": bool(hit.any() and y[hit].mean() >= selection.get("target_precision", 1.)),
            "achievable_on_val": selection["achievable_on_val"]}


def evaluate_comparison_models(models, selection, test):
    """[비교 평가 노드] 모든 튜닝을 끝낸 후 test에서 비교표·특징 제거표·중요도를 만든다.
    어떤 모델이 test에서 좋아 보여도 서비스 모델을 교체하거나 통과선을 다시 고르지 않는다.
    LR 계수는 표준화한 특징 기준, LGB 중요도는 gain 합을 1로 맞춘 값이다."""
    if test.empty:
        raise ValueError("모델 비교용 test 문의가 없습니다.")
    results = []
    with threadpool_limits(limits=selection["verifier_configuration"]["n_jobs"]):
        for name, selected in selection["models"].items():
            started = perf_counter()
            scores = test["sim"].to_numpy() if name == "similarity" else predict_rows(models[name], test, selected["features"])
            seconds = perf_counter() - started
            count = int(test["keep"].sum())
            model = models.get(name)
            stage2 = model.stage2_count(test.loc[test["keep"], selected["features"]]) if isinstance(model, CascadeClassifier) and count else 0
            fraction = stage2 / count if count else 0.
            passes = (len(model.models) if isinstance(model, SoftVotingClassifier) else 1 + fraction if isinstance(model, CascadeClassifier) else 0 if name == "similarity" else 1)
            results.append({"model": name, "architecture": selected.get("architecture", "baseline" if name == "similarity" else "single"),
                            "feature_count": len(selected.get("features", [])), "prediction_seconds": seconds,
                            "prediction_ms_per_query": seconds * 1000 / len(test), "stage2_queries": stage2,
                            "stage2_fraction_candidates": fraction, "model_passes_per_candidate": passes,
                            "serialized_model_bytes": len(pickle.dumps(model, protocol=5)) if model is not None else 0,
                            **measure_model(test, scores, {**selected, "target_precision": selection["target_precision"]})})
    all_results = pd.DataFrame(results)
    comparison = all_results.loc[~all_results["model"].str.startswith("without_")].reset_index(drop=True)
    ablation = all_results.loc[all_results["model"].eq("lightgbm_tuned") | all_results["model"].str.startswith("without_")].reset_index(drop=True)
    ablation["hit_rate_change_pp"] = (ablation["hit_rate"] - ablation.loc[ablation["model"].eq("lightgbm_tuned"), "hit_rate"].iloc[0]) * 100
    gains = models["lightgbm_tuned"].booster_.feature_importance(importance_type="gain").astype(float)
    importance = pd.DataFrame({"feature": FEATURES, "lightgbm_gain_share": gains / gains.sum() if gains.sum() else gains,
                               "logistic_standardized_coefficient": models["logistic"].named_steps["logisticregression"].coef_[0]})
    importance = importance.sort_values("lightgbm_gain_share", ascending=False).reset_index(drop=True)
    return comparison, ablation, importance
