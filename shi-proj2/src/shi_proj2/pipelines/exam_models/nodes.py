"""
This is a boilerplate pipeline 'exam_models'
generated using Kedro 0.19.15

모델 1(시험 점수 회귀)과 모델 2(시험 등급 분류)가 같은 노드를 쓴다.
task_params에 labels가 있으면 분류, 없으면 회귀로 동작한다.
"""

import logging

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from lightgbm import LGBMClassifier, LGBMRegressor
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import (
    HistGradientBoostingClassifier,
    HistGradientBoostingRegressor,
    RandomForestClassifier,
    RandomForestRegressor,
)
from sklearn.impute import SimpleImputer
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
    mean_absolute_error,
    mean_squared_error,
    r2_score,
)
from sklearn.model_selection import GroupKFold, GroupShuffleSplit, RandomizedSearchCV
from sklearn.pipeline import Pipeline, make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

logger = logging.getLogger(__name__)

plt.rcParams["font.family"] = "NanumGothic"
plt.rcParams["axes.unicode_minus"] = False

INK, MUTED, GRID, SURFACE, BAR = "#2b2b29", "#6b6b66", "#e4e3df", "#fcfcfb", "#2a78d6"

_ESTIMATORS = {
    "regression": {
        "ridge": Ridge,
        "random_forest": RandomForestRegressor,
        "lightgbm": LGBMRegressor,
        "hist_gradient_boosting": HistGradientBoostingRegressor,
    },
    "classification": {
        "logistic_regression": LogisticRegression,
        "random_forest": RandomForestClassifier,
        "lightgbm": LGBMClassifier,
        "hist_gradient_boosting": HistGradientBoostingClassifier,
    },
}


def _task(task_params: dict) -> str:
    return "classification" if "labels" in task_params else "regression"


def _columns(params: dict) -> list[str]:
    return params["features"]["numeric"] + params["features"]["categorical"]


def _build_pipeline(task: str, model_name: str, model_params: dict, params: dict) -> Pipeline:
    features, seed = params["features"], params["random_state"]
    preprocessor = ColumnTransformer([
        ("num", make_pipeline(SimpleImputer(strategy="median"), StandardScaler()), features["numeric"]),
        ("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), features["categorical"]),
    ], verbose_feature_names_out=False)

    estimator = _ESTIMATORS[task][model_name]
    kwargs = dict(model_params)
    if model_name in ("random_forest", "lightgbm", "hist_gradient_boosting"):
        kwargs["random_state"] = seed
    if model_name in ("random_forest", "lightgbm"):
        kwargs["n_jobs"] = -1
    if model_name == "lightgbm":
        kwargs["verbose"] = -1
    return Pipeline([("pre", preprocessor), ("model", estimator(**kwargs))])


def _scores(task: str, y_true, y_pred, task_params: dict) -> dict:
    if task == "regression":
        return {
            "r2": r2_score(y_true, y_pred),
            "mae": mean_absolute_error(y_true, y_pred),
            "rmse": float(np.sqrt(mean_squared_error(y_true, y_pred))),
        }
    return {
        "accuracy": accuracy_score(y_true, y_pred),
        "macro_f1": f1_score(y_true, y_pred, labels=task_params["labels"], average="macro", zero_division=0),
    }


def _primary_metric(task: str) -> str:
    return "r2" if task == "regression" else "macro_f1"


def split_by_student(df: pd.DataFrame, params: dict) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """학생 단위로 70:15:15 분할. 한 학생의 4회차 관측은 모두 같은 셋에 들어간다."""
    split, seed, groups = params["split"], params["random_state"], df[params["group_column"]]
    holdout = split["val_size"] + split["test_size"]

    train_idx, rest_idx = next(GroupShuffleSplit(n_splits=1, test_size=holdout, random_state=seed).split(df, groups=groups))
    rest = df.iloc[rest_idx]
    val_idx, test_idx = next(
        GroupShuffleSplit(n_splits=1, test_size=split["test_size"] / holdout, random_state=seed)
        .split(rest, groups=rest[params["group_column"]])
    )
    train, val, test = df.iloc[train_idx], rest.iloc[val_idx], rest.iloc[test_idx]

    for name, part in [("train", train), ("val", val), ("test", test)]:
        logger.info("%s: %d행, 학생 %d명", name, len(part), part[params["group_column"]].nunique())
    return train, val, test


def compare_models(train: pd.DataFrame, val: pd.DataFrame, params: dict, task_params: dict) -> pd.DataFrame:
    task, cols, target = _task(task_params), _columns(params), task_params["target"]
    # 기준선: 학습셋 평균(회귀) / 최빈 등급(분류)으로만 예측
    baseline = train[target].mean() if task == "regression" else train[target].mode()[0]
    rows = [{"model": "baseline", **_scores(task, val[target], np.full(len(val), baseline), task_params)}]
    for model_name, model_params in task_params["candidates"].items():
        model = _build_pipeline(task, model_name, model_params, params).fit(train[cols], train[target])
        rows.append({"model": model_name, **_scores(task, val[target], model.predict(val[cols]), task_params)})
        logger.info("%s: %s", model_name, {k: round(v, 4) for k, v in rows[-1].items() if k != "model"})
    return pd.DataFrame(rows).sort_values(_primary_metric(task), ascending=False).reset_index(drop=True).round(4)


def tune_final_model(
    train: pd.DataFrame, val: pd.DataFrame, comparison: pd.DataFrame, params: dict, task_params: dict
) -> tuple[Pipeline, dict]:
    """검증셋 1위 모델을 학습+검증 데이터에서 학생 단위 GroupKFold로 튜닝한다. 테스트셋은 쓰지 않는다."""
    task, cols, target = _task(task_params), _columns(params), task_params["target"]
    best = comparison[comparison["model"] != "baseline"].iloc[0]
    model_name = best["model"]
    train_val = pd.concat([train, val])

    search = RandomizedSearchCV(
        _build_pipeline(task, model_name, task_params["candidates"][model_name], params),
        param_distributions=task_params["search_space"][model_name],
        n_iter=params["tuning"]["n_iter"],
        scoring=task_params["scoring"],
        cv=GroupKFold(n_splits=params["tuning"]["cv_folds"]),
        random_state=params["random_state"],
        n_jobs=-1 if model_name not in ("random_forest", "lightgbm") else 1,
    )
    search.fit(train_val[cols], train_val[target], groups=train_val[params["group_column"]])

    cv = pd.DataFrame(search.cv_results_)
    summary = {
        "model": model_name,
        f"validation_{_primary_metric(task)}_before_tuning": float(best[_primary_metric(task)]),
        "cv": f"GroupKFold({params['tuning']['cv_folds']}) by {params['group_column']}",
        "scoring": task_params["scoring"],
        "best_params": {k: (v.item() if isinstance(v, np.generic) else v) for k, v in search.best_params_.items()},
        "cv_score_mean": float(search.best_score_),
        "cv_score_std": float(cv.loc[search.best_index_, "std_test_score"]),
    }
    logger.info("튜닝 결과: %s", summary)
    return search.best_estimator_, summary


def evaluate_test(model: Pipeline, test: pd.DataFrame, params: dict, task_params: dict) -> dict:
    task, cols, target = _task(task_params), _columns(params), task_params["target"]
    pred = model.predict(test[cols])
    metrics = {k: round(float(v), 4) for k, v in _scores(task, test[target], pred, task_params).items()}
    metrics["n_rows"], metrics["n_students"] = len(test), int(test[params["group_column"]].nunique())

    if task == "regression":
        residual = test[target] - pred
        # 서비스 화면의 예상 범위: 테스트 잔차의 10~90% 구간 (80% 구간)
        metrics["interval_80"] = {"lower": round(float(residual.quantile(0.1)), 4), "upper": round(float(residual.quantile(0.9)), 4)}
    else:
        labels = task_params["labels"]
        metrics["confusion_matrix"] = {
            "labels(행=실제, 열=예측)": labels,
            "matrix": confusion_matrix(test[target], pred, labels=labels).tolist(),
        }
        metrics["per_class"] = classification_report(test[target], pred, labels=labels, output_dict=True, zero_division=0)
    logger.info("테스트셋: %s", {k: v for k, v in metrics.items() if k not in ("confusion_matrix", "per_class")})
    return metrics


def explain_permutation(model: Pipeline, test: pd.DataFrame, params: dict, task_params: dict) -> tuple[pd.DataFrame, plt.Figure]:
    cols, labels = _columns(params), params["feature_labels"]
    result = permutation_importance(
        model, test[cols], test[task_params["target"]],
        scoring=task_params["scoring"], n_repeats=params["explain"]["permutation_repeats"],
        random_state=params["random_state"], n_jobs=1,
    )
    importance = (
        pd.DataFrame({
            "feature": cols,
            "변수": [labels.get(c, c) for c in cols],
            "importance_mean": result.importances_mean,
            "importance_std": result.importances_std,
        })
        .sort_values("importance_mean", ascending=False)
        .reset_index(drop=True)
    )

    fig, ax = plt.subplots(figsize=(8, 5.5))
    fig.patch.set_facecolor(SURFACE)
    ax.set_facecolor(SURFACE)
    plot_df = importance.iloc[::-1]
    ax.barh(plot_df["변수"], plot_df["importance_mean"], xerr=plot_df["importance_std"], color=BAR,
            error_kw={"ecolor": INK, "elinewidth": 1}, zorder=2)
    ax.axvline(0, color=MUTED, linewidth=1)
    ax.grid(axis="x", color=GRID, zorder=0)
    ax.tick_params(colors=INK, length=0)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    metric_name = "R²" if _task(task_params) == "regression" else "Macro F1"
    ax.set_xlabel(f"{metric_name} 감소량 (해당 변수를 섞었을 때, 테스트셋)", color=MUTED)
    ax.set_title(f"변수 중요도: {task_params['target']}", loc="left", color=INK)
    fig.tight_layout()
    return importance.round(5), fig


def predict_scenarios(model: Pipeline, metrics: dict, params: dict, task_params: dict) -> dict:
    """예시 학생 한 명에 대해 실험 집단만 바꿔 예측한다 (서비스 결과 화면용)."""
    task, cols = _task(task_params), _columns(params)
    rows = pd.DataFrame([{**params["example_student"], "Treatment arm": arm} for arm in params["arms"]])[cols]

    scenarios = {}
    if task == "regression":
        interval = metrics["interval_80"]
        for arm, name, pred in zip(params["arms"], params["arms"].values(), model.predict(rows)):
            scenarios[name] = {
                "arm": arm,
                "예상_시험점수(0~100)": round(100 * float(np.clip(pred, 0, 1)), 1),
                "80%_예상범위": [
                    round(100 * float(np.clip(pred + interval["lower"], 0, 1)), 1),
                    round(100 * float(np.clip(pred + interval["upper"], 0, 1)), 1),
                ],
            }
    else:
        classes = list(model.classes_)
        for arm, name, proba in zip(params["arms"], params["arms"].values(), model.predict_proba(rows)):
            scenarios[name] = {
                "arm": arm,
                **{f"{label}_확률(%)": round(100 * float(proba[classes.index(label)]), 1) for label in task_params["labels"]},
            }
    result = {"example_student": params["example_student"], "scenarios": scenarios}
    logger.info("시나리오 예측: %s", scenarios)
    return result
