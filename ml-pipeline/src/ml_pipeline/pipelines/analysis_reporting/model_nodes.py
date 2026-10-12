"""보고서 3절: 같은 후보·11개 특징으로 모델을 비교하고 특징을 빼 보는 실험.
튜닝 함수는 test를 아예 받지 않는다. 연구용 모델을 바꿔도 서비스용 verifier_model은 보존한다."""
from itertools import product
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

from ml_pipeline.modeling.composites import (SoftVotingClassifier, HardVotingClassifier, CascadeClassifier,
                                          CascadeChainClassifier, voting_scores, cascade_trace)
from ml_pipeline.features import FEATURES
from ml_pipeline.modeling.settings import comparison_defaults, validate_model_settings
from ml_pipeline.modeling.selection import resolve_models, composite_specs
from ml_pipeline.pipelines.cache_building.nodes import consultation_bucket
from ml_pipeline.pipelines.evaluation.nodes import threshold_curve
from ml_pipeline.modeling.thresholds import exact_threshold, display_curve

logger = logging.getLogger(__name__)
# 보고서의 네 묶음이다. 어느 재료를 빼면 성능이 바뀌는지 같은 조건에서 비교한다.
FEATURE_GROUPS = {"similarity": FEATURES[:2], "cluster": FEATURES[2:6], "surface": FEATURES[6:8], "words": FEATURES[8:]}


def choose_threshold(frame, scores, target, similarity=False, candidate_similarity=.8, min_hits=1):
    """val에서 목표 정밀도를 넘는 통과선 중 적중률이 가장 큰 것을 고른다.
    없으면 None을 반환하여 실제 평가에서 아무 문의도 채택하지 않게 한다."""
    grid = np.round(np.arange(candidate_similarity if candidate_similarity is not None else 0., 1.0001, .005), 3) if similarity else np.round(np.arange(0, 1.0001, .01), 2)
    curve = threshold_curve(frame, scores, grid)
    eligible = curve.loc[curve["precision"].ge(target) & curve["hits"].ge(min_hits)]
    row = eligible.sort_values(["hit_rate", "threshold"], ascending=[False, True]).iloc[0] if len(eligible) else None
    if not similarity:
        row = exact_threshold(frame, scores, target, min_hits)
        curve = display_curve(frame, scores, grid, row)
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


def fit_trial(kind, training, names, parameters, verifier, controls=None):
    """모든 단일 모델을 같은 T 내부 약 90%로 학습하여 자료 수를 맞춘다.
    나머지 약 10%는 부스팅 모델의 조기 종료에만 쓴다. 상담 단위로 나누며 val/test를 섞지 않는다."""
    controls = controls or {}
    stopping = None if controls.get("disable_early_stopping", False) else controls.get("early_stopping_rounds", 100)
    inner = training["consult_id"].map(lambda value: consultation_bucket(value, 10)).eq(0)
    if training.loc[~inner].empty or training.loc[~inner, "y"].nunique() != 2:
        raise ValueError("공통 학습 자료에 정답·오답이 모두 필요합니다.")
    fitting = training.loc[~inner]
    if kind == "logistic":
        model = make_pipeline(StandardScaler(), LogisticRegression(max_iter=controls.get("max_iter", 3000), random_state=verifier["seed"], **parameters))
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
                                  n_jobs=verifier["n_jobs"], early_stopping_rounds=stopping)
            model.fit(fitting[names], fitting["y"], eval_set=[(checking[names], checking["y"])], verbose=False)
        else:
            model = CatBoostClassifier(**parameters, loss_function="Logloss", eval_metric="PRAUC",
                                       task_type="CPU", random_seed=verifier["seed"], thread_count=verifier["n_jobs"],
                                       allow_writing_files=False, verbose=False)
            model.fit(fitting[names], fitting["y"], eval_set=(checking[names], checking["y"]),
                      early_stopping_rounds=stopping, use_best_model=stopping is not None, verbose=False)
    elif kind == "lightgbm_tuned":
        inner = training["consult_id"].map(lambda value: consultation_bucket(value, 10)).eq(0)
        for subset in (training.loc[~inner], training.loc[inner]):
            if subset.empty or subset["y"].nunique() != 2:
                raise ValueError("LGB 내부 학습/점검 자료에 정답·오답이 모두 필요합니다.")
        model = lgb.LGBMClassifier(**parameters, subsample=controls.get("subsample", .8), subsample_freq=1,
                                   metric="average_precision", random_state=verifier["seed"], n_jobs=verifier["n_jobs"], verbose=-1)
        model.fit(training.loc[~inner, names], training.loc[~inner, "y"],
                  eval_set=[(training.loc[inner, names], training.loc[inner, "y"])],
                  callbacks=[lgb.early_stopping(stopping, verbose=False)] if stopping is not None else [])
    else:
        raise ValueError(f"지원하지 않는 비교 모델: {kind}")
    return model


def tune_composite_models(models, val, target, config, selected_models=None, specs=None):
    """후보군에서 만든 앙상블·1차→2차 구조를 val에서 선택한다. test는 받지 않는다.
    부품 모델은 한 번씩 학습한 결과를 공유하고, 가중치·구간 탐색은 val 점수를 재사용한다.
    실제 추론에서는 SoftVoting/Cascade 객체가 필요한 부품을 직접 호출한다."""
    choose = partial(choose_threshold, min_hits=config.get("min_val_hits", 1))
    added, selections, trials, curves = {}, {}, [], []
    if specs is None:
        chosen, _ = resolve_models(selected_models, composite_search=config.get("composite_search"))
        specs = composite_specs(chosen, config.get("composite_search"))
    required = set()
    for spec in specs:
        required.update(spec.get("members", [spec.get("first"), spec.get("second")]))
    scores = {name: predict_rows(models[name], val, FEATURES) for name in required}
    legacy_weights = config.get("voting_weights", config.get("voting_lgb_weights", [.25, .5, .75]))
    boundary_candidates = config.get("cascade_boundaries", [[.05, .8], [.1, .9], [.2, .95]])
    keep = val["keep"].to_numpy(dtype=bool)
    for spec in specs:
        name = spec["name"]
        members = spec.get("members", [spec.get("first"), spec.get("second")])
        matrix = np.column_stack([scores[member] for member in members])
        if spec["architecture"] in {"soft_voting", "hard_voting"}:
            mode = spec.get("weight_mode", "tune")
            shares_list = [[1 / len(members)] * len(members)] if mode == "equal" or not spec.get("legacy") else []
            if mode == "manual":
                values = np.array([spec["weights"][member] for member in members], dtype=float)
                shares_list = [(values / values.sum()).tolist()]
            if mode == "tune":
                weights = spec.get("weight_candidates", legacy_weights)
                if not weights or any(type(value) not in (int, float) or not np.isfinite(value) or not 0 < value < 1 for value in weights):
                    raise ValueError("앙상블 가중치 후보는 0과 1 사이의 유한한 숫자여야 합니다.")
                focus_indices = [len(members) - 1] if spec.get("legacy") else range(len(members))
                for focus in focus_indices:
                    for weight in weights:
                        shares = [(1 - weight) / (len(members) - 1)] * len(members)
                        shares[focus] = weight
                        if not any(np.allclose(shares, previous, rtol=0, atol=1e-12) for previous in shares_list):
                            shares_list.append(shares)
            best = None
            for index, shares in enumerate(shares_list, 1):
                hard = spec["architecture"] == "hard_voting"
                probabilities = voting_scores(matrix, shares, spec["vote_threshold"], spec["tie_policy"]) if hard else matrix @ shares
                selected, curve = choose(val, probabilities, target)
                parameters = {"members": members, "weights": shares, "weight_mode": mode}
                if hard:
                    parameters.update(vote_threshold=spec["vote_threshold"], tie_policy=spec["tie_policy"])
                trials.append({"model": name, "trial": index, "parameters": json.dumps(parameters), **selected})
                if best is None or selected["val_hit_rate"] > best["val_hit_rate"]:
                    best = {**selected, "features": FEATURES, "parameters": parameters, "fit_seconds": 0., "architecture": spec["architecture"]}
                    parts = [models[member] for member in members]
                    winner = HardVotingClassifier(parts, shares, spec["vote_threshold"], spec["tie_policy"]) if hard else SoftVotingClassifier(parts, shares)
                    winner_curve = curve
        else:
            mode = spec.get("boundary_mode", "tune")
            routing = spec.get("routing", "uncertain")
            if mode == "fixed":
                boundaries = spec["boundaries"]
                if len(boundaries) == 1:
                    boundaries = boundaries * (len(members) - 1)
                plans = [boundaries]
            else:
                if not boundary_candidates or len(boundary_candidates) ** (len(members) - 1) > 64:
                    raise ValueError("캐스케이드 경계 탐색은 구조당 1~64조합입니다. 직접 입력하거나 후보를 줄이세요.")
                plans = product(boundary_candidates, repeat=len(members) - 1)
            best, best_key = None, None
            for index, boundaries in enumerate(plans, 1):
                boundaries = [list(pair) for pair in boundaries]
                combined, counts = cascade_trace(matrix, boundaries, routing, keep)
                selected, curve = choose(val, combined, target)
                fractions = [count / keep.sum() if keep.any() else 0. for count in counts]
                parameters = {"members": members, "first": members[0], "second": members[1], "routing": routing,
                              "boundary_mode": mode, "boundaries": boundaries,
                              "reject_below": boundaries[0][0], "accept_above": boundaries[0][1]}
                trials.append({"model": name, "trial": index, "parameters": json.dumps(parameters),
                               "val_stage2_fraction": fractions[1], "val_stage_fractions_json": json.dumps(fractions), **selected})
                # 같은 val 적중률이면 전체 단계 호출 합계가 적은 구조를 선택한다.
                key = (selected["val_hit_rate"], -sum(fractions))
                if best_key is None or key > best_key:
                    best_key = key
                    best = {**selected, "features": FEATURES, "parameters": parameters, "fit_seconds": 0., "architecture": "cascade",
                            "val_stage2_fraction": fractions[1], "val_stage_fractions": fractions}
                    winner = CascadeChainClassifier([models[member] for member in members], boundaries, routing)
                    winner_curve = curve
        added[name], selections[name] = winner, best
        curves.append(winner_curve.assign(model=name))
    return added, selections, trials, curves


def tune_comparison_models(train, val, base_model, config, verifier, logistic_config=None,
                           forest_config=None, xgboost_config=None, catboost_config=None, lightgbm_config=None):
    """[비교 학습 노드] LR·RF·XGBoost·CatBoost·LightGBM을 같은 자료로 학습하고 val로 선택한다.
    입력: T 후보, val 후보, 기존 LGB, 탐색 설정. test는 입력에 없다.
    출력: 선택된 연구 모델, 기준/특징/설정 기록, 전체 튜닝표, val 곡선.
    같은 11개 특징을 사용하고 의도 라벨은 정답 y로만 쓴다.
    이어서 선택된 LGB의 특징 네 묶음을 하나씩 빼서 다시 학습한다.
    기존 서비스 모델은 자동 교체하지 않는다."""
    choose = partial(choose_threshold, min_hits=verifier.get("min_val_hits",200))
    requested, effective = resolve_models(config.get("selected_models"), composites=config.get("composites", True), composite_search=config.get("composite_search"))
    training = train.loc[train["keep"]].reset_index(drop=True)
    if training.empty or training["y"].nunique() != 2 or val.empty:
        raise ValueError("모델 비교용 T 후보에 정답·오답과 별도 val 문의가 필요합니다.")
    if list(base_model.feature_name_) != FEATURES:
        raise ValueError("기존 LGB 특징 순서와 비교 특징 순서가 다릅니다.")
    for frame in (training, val.loc[val["keep"]]):
        if not np.isfinite(frame[FEATURES].to_numpy(dtype=float)).all():
            raise ValueError("학습 후보의 11개 특징에 결측/무한 값이 있습니다.")
    base_parameters = {name: base_model.get_params()[name] for name in ("n_estimators", "learning_rate", "num_leaves", "min_child_samples", "colsample_bytree")}
    base_parameters["reg_lambda"] = base_model.get_params().get("reg_lambda", 0.0)
    models, selections, trials, curves = {"lightgbm_base": base_model}, {}, [], []
    target = verifier["target_precision"]
    if "similarity" in effective:
        selections["similarity"], curve = choose(val, val["sim"].to_numpy(), target, True, verifier["candidate_similarity"])
        selections["similarity"].update(fit_seconds=0.)
        curves.append(curve.assign(model="similarity"))
    selections["lightgbm_base"], curve = choose(val, predict_rows(base_model, val, FEATURES), target)
    selections["lightgbm_base"].update(features=FEATURES, parameters=base_parameters, fit_seconds=getattr(base_model, "_shi_fit_seconds", None))
    curves.append(curve.assign(model="lightgbm_base"))
    # 모델 이름마다 자기 YAML을 받는다. 다른 모델의 반복 상한·조기 종료 설정은 참조하지 않는다.
    controls = comparison_defaults(config, verifier)
    for kind, supplied in zip(controls, (logistic_config, forest_config, xgboost_config, catboost_config, lightgbm_config)):
        controls[kind].update(supplied or {})
    controls = validate_model_settings(controls)
    searches = {
        "logistic": [{"C": value} for value in controls["logistic"]["C"]],
        "random_forest": [{"n_estimators": controls["random_forest"]["n_estimators"], "min_samples_leaf": leaf, "max_features": features}
                          for leaf in controls["random_forest"]["min_samples_leaf"] for features in controls["random_forest"]["max_features"]],
    }
    for kind, fixed, space_names in (
        ("xgboost", "n_estimators", ("max_depth", "learning_rate", "reg_lambda")),
        ("catboost", "iterations", ("depth", "learning_rate", "l2_leaf_reg")),
        ("lightgbm_tuned", "n_estimators", ("num_leaves", "min_child_samples", "learning_rate", "colsample_bytree", "reg_lambda")),
    ):
        settings = controls[kind]
        space = {name: settings[name] for name in space_names}
        searches[kind] = [{fixed: settings[fixed], **trial} for trial in ParameterSampler(
            space, n_iter=settings["trials"], random_state=verifier["seed"])]
    with threadpool_limits(limits=verifier["n_jobs"]):
        for kind, search in searches.items():
            if kind not in effective:
                continue
            if not search:
                raise ValueError(f"{kind} 탐색 조합이 비어 있습니다.")
            # 튜닝 LGB가 기존 설정보다 나쁘면 기존 모델을 연구 비교의 기준으로 유지한다.
            best = dict(selections["lightgbm_base"]) if kind == "lightgbm_tuned" else None
            winner = base_model if best else None
            for index, parameters in enumerate(search, 1):
                started = perf_counter()
                model = fit_trial(kind, training, FEATURES, parameters, verifier, controls[kind])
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
        if composite_specs(requested, config.get("composite_search")):
            added, selected, extra_trials, extra_curves = tune_composite_models(models, val, target, {**config,"min_val_hits":verifier.get("min_val_hits",200)}, specs=composite_specs(requested, config.get("composite_search")))
            models.update(added); selections.update(selected); trials.extend(extra_trials); curves.extend(extra_curves)
        # 특징 제거도 val에서만 통과선을 고른다. test에서는 이미 고른 것을 적용한다.
        for group, removed in (FEATURE_GROUPS.items() if config.get("run_ablation", True) and "lightgbm_tuned" in effective else []):
            names = [name for name in FEATURES if name not in removed]
            parameters = selections["lightgbm_tuned"]["parameters"]
            started = perf_counter()
            model = fit_trial("lightgbm_tuned", training, names, parameters, verifier, controls["lightgbm_tuned"])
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
                "target_precision": float(target), "training_split": "T consultations md5 % 10 != 0 for every classifier", "service_model": "lightgbm_base", "prediction_timing_scope": "feature-ready batch prediction; excludes BGE/retrieval and reporting", "configuration": config, "verifier_configuration": verifier, "model_settings": controls, "requested_models": requested, "effective_models": effective, "models": selections}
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
            stage_counts = []
            if isinstance(model, CascadeChainClassifier):
                stage_counts = model.stage_counts(test.loc[test["keep"], selected["features"]]) if count else [0] * len(model.models)
                stage2 = stage_counts[1]
                passes = sum(stage_counts) / count if count else 0.
            elif isinstance(model, CascadeClassifier):
                stage2 = model.stage2_count(test.loc[test["keep"], selected["features"]]) if count else 0
                passes = 1 + stage2 / count if count else 0.
            else:
                stage2 = 0
                passes = len(model.models) if isinstance(model, SoftVotingClassifier) and count else int(name != "similarity" and count > 0)
            fraction = stage2 / count if count else 0.
            results.append({"model": name, "architecture": selected.get("architecture", "baseline" if name == "similarity" else "single"),
                            "feature_count": len(selected.get("features", [])), "parameters_json": json.dumps(selected.get("parameters", {})), "prediction_seconds": seconds,
                            "prediction_ms_per_query": seconds * 1000 / len(test), "stage2_queries": stage2,
                            "stage2_fraction_candidates": fraction, "model_passes_per_candidate": passes,
                            "stage_fractions_json": json.dumps([value / count if count else 0. for value in stage_counts]),
                            "serialized_model_bytes": len(pickle.dumps(model, protocol=5)) if model is not None else 0,
                            **measure_model(test, scores, {**selected, "target_precision": selection["target_precision"]})})
    all_results = pd.DataFrame(results)
    comparison = all_results.loc[~all_results["model"].str.startswith("without_")].reset_index(drop=True)
    ablation = all_results.loc[all_results["model"].eq("lightgbm_tuned") | all_results["model"].str.startswith("without_")].reset_index(drop=True)
    ablation["hit_rate_change_pp"] = ((ablation["hit_rate"] - ablation.loc[ablation["model"].eq("lightgbm_tuned"), "hit_rate"].iloc[0]) * 100
                                    if len(ablation) else pd.Series(dtype=float))
    importance_model = "lightgbm_tuned" if "lightgbm_tuned" in models else "lightgbm_base"
    gains = models[importance_model].booster_.feature_importance(importance_type="gain").astype(float)
    importance = pd.DataFrame({"feature": FEATURES, "lightgbm_gain_share": gains / gains.sum() if gains.sum() else gains,
                               "lightgbm_model": importance_model,
                               "logistic_standardized_coefficient": models["logistic"].named_steps["logisticregression"].coef_[0] if "logistic" in models else np.nan})
    importance = importance.sort_values("lightgbm_gain_share", ascending=False).reset_index(drop=True)
    return comparison, ablation, importance
