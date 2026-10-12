"""스윕 = 같은 시험 재료로 숫자 하나만 바꿔 반복 학습하기. 실제 점수만 기록한다."""
from copy import deepcopy
import hashlib
import io
import json
import logging
from time import perf_counter

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, roc_auc_score, accuracy_score, f1_score
from threadpoolctl import threadpool_limits

from ml_pipeline.features import FEATURES
from ml_pipeline.modeling.settings import comparison_defaults, validate_model_settings, SCHEMA
from ml_pipeline.modeling.sweep import validate_sweep, sweep_values, plot_group
from ml_pipeline.pipelines.analysis_reporting.model_nodes import fit_trial, predict_rows, choose_threshold
from ml_pipeline.pipelines.cache_building.nodes import consultation_bucket

logger = logging.getLogger(__name__)


def _fingerprint(frame):
    """원문을 보고서에 넣지 않고 특징·정답·상담 ID의 지문으로 같은 자료인지 확인한다."""
    columns = [name for name in ["consult_id", "qa_id", *FEATURES, "y", "keep"] if name in frame]
    return hashlib.sha256(pd.util.hash_pandas_object(frame[columns], index=False).values.tobytes()).hexdigest()


def _rounds(model, kind):
    """지정한 상한과 실제 사용한 나무/회차가 다를 수 있으므로 둘 다 기록한다."""
    if kind == "logistic":
        count = int(np.max(model.named_steps["logisticregression"].n_iter_))
        return count, count
    if kind == "random_forest":
        return len(model.estimators_), len(model.estimators_)
    if kind == "xgboost":
        fitted = int(model.get_booster().num_boosted_rounds())
        try: used = int(model.best_iteration) + 1
        except AttributeError: used = fitted
        return fitted, used
    if kind == "catboost":
        history = model.get_evals_result().get("learn", {})
        fitted = len(next(iter(history.values()))) if history else int(model.tree_count_)
        return fitted, int(model.tree_count_)
    return int(model.n_estimators_), int(model.best_iteration_ or model.n_estimators_)


def _fit_settings(kind, settings, verifier):
    """고정한 값과 변화시킬 값을 실제 학습 함수의 인자로 연결한다."""
    if kind == "logistic": return {"C": settings["C"]}, kind
    if kind == "random_forest": return {k: settings[k] for k in ("n_estimators", "min_samples_leaf", "max_features")}, kind
    if kind == "xgboost": return {k: settings[k] for k in ("n_estimators", "max_depth", "learning_rate", "reg_lambda")}, kind
    if kind == "catboost": return {k: settings[k] for k in ("iterations", "depth", "learning_rate", "l2_leaf_reg")}, kind
    keys = ("n_estimators", "num_leaves", "min_child_samples", "learning_rate", "colsample_bytree", "reg_lambda")
    return {k: settings.get(k, verifier.get(k, 0.)) for k in keys}, "lightgbm_tuned"


def run_parameter_sweep(train, val, config, verifier, logistic=None, forest=None, xgb=None, cat=None, lgb=None):
    """한 모델의 한 항목만 바꿔 새로 학습한다. 모든 모델은 같은 T 내부 약 90%로 학습한다.
    조기 종료를 켜면 나머지 T 내부 약 10%만 멈춤 점검에 쓴다. val/test는 학습에 쓰지 않는다.
    채택선은 고정값 또는 val 목표 정밀도 방식 중 선택한다. test는 함수 입력에 없다.
    모델은 한 번에 하나만 메모리에 두고 모든 지점의 검증 숫자를 반환한다.
    """
    config = validate_sweep(config)
    controls = comparison_defaults({}, verifier)
    for name, supplied in zip(controls, (logistic, forest, xgb, cat, lgb)):
        controls[name].update(supplied or {})
    controls["lightgbm_base"] = {k: verifier[k] for k in SCHEMA["lightgbm_base"]}
    controls = validate_model_settings(controls)
    fixed = {}
    for name in config["models"]:
        # 화면에 여러 후보가 남아 있어도 임의 조합 탐색은 하지 않는다. 첫 값을 고정하고 기록한다.
        fixed[name] = {k: value[0] if isinstance(value, list) else value for k, value in controls[name].items() if k != "trials"}
    if "lightgbm_base" in fixed:
        # 기본 모델의 화면에 없는 비율도 현재 verifier 설정을 그대로 고정하고 기록한다.
        fixed["lightgbm_base"].update(subsample=verifier.get("subsample", .8),
                                      colsample_bytree=verifier.get("colsample_bytree", .8),
                                      reg_lambda=verifier.get("reg_lambda", 0.))
    training = train.loc[train["keep"]].reset_index(drop=True)
    keep = val["keep"].to_numpy(dtype=bool)
    if training.empty or training.y.nunique() != 2 or val.empty or not keep.any():
        raise ValueError("스윕에는 정답·오답을 가진 T 후보와 별도 val 후보가 필요합니다.")
    for frame in (training, val.loc[keep]):
        if not np.isfinite(frame[FEATURES].to_numpy(dtype=float)).all() or not frame.y.isin([0, 1]).all():
            raise ValueError("스윕 특징의 결측·무한 값 또는 0/1 정답을 확인하세요.")
    if set(training.consult_id) & set(val.consult_id):
        raise ValueError("T와 val에 같은 상담 ID가 있습니다. 자료 분리를 확인하세요.")
    rows = []
    total = sum(len(sweep_values(name, spec)) for name, spec in config["models"].items())
    with threadpool_limits(limits=verifier["n_jobs"]):
        for name, spec in config["models"].items():
            for point, value in enumerate(sweep_values(name, spec), 1):
                settings = {**fixed[name], spec["parameter"]: value,
                            "disable_early_stopping": not config["early_stopping"]}
                params, trainer = _fit_settings(name, settings, verifier)
                started = perf_counter()
                model = fit_trial(trainer, training, FEATURES, params, verifier, settings)
                seconds = perf_counter() - started
                scores = predict_rows(model, val, FEATURES)
                if not np.isfinite(scores[keep]).all():
                    raise ValueError(f"{name}: 유효하지 않은 검증 점수입니다.")
                if config["threshold_mode"] == "val_target":
                    selected, _ = choose_threshold(val, scores, verifier["target_precision"], min_hits=verifier.get("min_val_hits", 1))
                    threshold = selected["threshold"]
                else: threshold = config["fixed_threshold"]
                accepted = keep & (scores >= threshold) if threshold is not None else np.zeros(len(val), dtype=bool)
                hits = int(accepted.sum()); tp = int(val.loc[accepted, "y"].sum())
                y = val.loc[keep, "y"].to_numpy(); decision = accepted[keep]
                fitted, used = _rounds(model, name)
                rows.append({"model": name, "parameter": spec["parameter"], "value": value, "point": point,
                             "plot_group": plot_group(spec["parameter"]), "threshold": threshold,
                             "precision": tp / hits if hits else None, "hit_rate": hits / len(val), "hits": hits,
                             "candidate_accuracy": float(accuracy_score(y, decision)), "candidate_f1": float(f1_score(y, decision, zero_division=0)),
                             "candidate_ap": float(average_precision_score(y, scores[keep])) if len(np.unique(y)) == 2 else None,
                             "candidate_roc_auc": float(roc_auc_score(y, scores[keep])) if len(np.unique(y)) == 2 else None,
                             "fit_seconds": seconds, "fitted_rounds": fitted, "effective_rounds": used,
                             "early_stopping": config["early_stopping"], "threshold_mode": config["threshold_mode"],
                             "parameters": json.dumps({k: v for k, v in settings.items() if k != "disable_early_stopping"}, sort_keys=True)})
                logger.info("스윕 %s/%s · %s · %s=%s · AP=%s · 실제 사용 회차=%s",len(rows),total,name,spec["parameter"],value,rows[-1]["candidate_ap"],used)
                del model
    summary = {"evaluation_split": "val", "training_split": "T consultation md5 % 10 != 0", "features": FEATURES,
               "config": config, "fixed_settings": fixed, "fits": len(rows), "training_candidates": len(training),
               "fitting_candidates": int(training.consult_id.map(lambda x: consultation_bucket(x,10)).ne(0).sum()),
               "validation_queries": len(val), "validation_candidates": int(keep.sum()), "seed": verifier["seed"],
               "target_precision": verifier["target_precision"], "train_sha256": _fingerprint(train), "val_sha256": _fingerprint(val)}
    return pd.DataFrame(rows), summary


def create_sweep_report(results, summary):
    """CSV와 PNG를 남긴다. 다른 단위의 변화 항목은 같은 그래프 축에 섞지 않는다."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    output = {"sweep.csv": results.to_csv(index=False), "summary.json": json.dumps(summary, ensure_ascii=False, indent=2),
              "README.md": "# Parameter sweep\n\nValidation only. Each point is a fresh model fit. Other settings and input candidates are fixed.\n"
                           "AP/AUC/accuracy/F1 use candidate rows. Hit rate uses all validation queries.\n"
                           "n_estimators/iterations are different algorithms' tree/round limits, not equivalent work.\n"
                           "Models are not promoted. Use an independent test set after selecting settings.\n"}
    for group, data in results.groupby("plot_group", sort=True):
        fig, axes = plt.subplots(1, 2, figsize=(12, 4), constrained_layout=True)
        for name, rows in data.groupby("model", sort=True):
            rows = rows.sort_values("value")
            for ax, metric in zip(axes, ("candidate_ap", "hit_rate")):
                ax.plot(rows.value, rows[metric], marker="o", markersize=3, label=name)
                ax.set_xlabel(group);ax.set_ylabel("Validation " + metric);ax.set_ylim(0, 1);ax.grid(alpha=.25)
        axes[0].legend(fontsize=8);axes[1].legend(fontsize=8)
        stream = io.BytesIO();fig.savefig(stream, format="png", dpi=160);plt.close(fig)
        output[group + ".png"] = stream.getvalue()
    return output
