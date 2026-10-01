"""
This is a boilerplate pipeline 'dependency_model'
generated using Kedro 0.19.15
"""

import logging

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import shap
from lightgbm import LGBMClassifier
from sklearn.base import clone
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
)
from sklearn.model_selection import RandomizedSearchCV, StratifiedKFold, train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

logger = logging.getLogger(__name__)

plt.rcParams["font.family"] = "NanumGothic"
plt.rcParams["axes.unicode_minus"] = False


def _feature_columns(params: dict) -> list[str]:
    return params["features"]["numeric"] + params["features"]["categorical"]


def _build_pipeline(model_name: str, balanced: bool, features: dict, model_params: dict, random_state: int) -> Pipeline:
    transformers = []
    if features["numeric"]:
        transformers.append(("num", StandardScaler(), features["numeric"]))
    if features["categorical"]:
        transformers.append(("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), features["categorical"]))
    preprocessor = ColumnTransformer(transformers, verbose_feature_names_out=False)

    class_weight = "balanced" if balanced else None
    if model_name == "logistic_regression":
        # lbfgs + 다중 클래스 = 다항(multinomial) 로지스틱 회귀
        clf = LogisticRegression(class_weight=class_weight, **model_params)
    elif model_name == "random_forest":
        clf = RandomForestClassifier(class_weight=class_weight, random_state=random_state, n_jobs=-1, **model_params)
    elif model_name == "lightgbm":
        clf = LGBMClassifier(class_weight=class_weight, random_state=random_state, n_jobs=-1, verbose=-1, **model_params)
    elif model_name == "hist_gradient_boosting":
        clf = HistGradientBoostingClassifier(class_weight=class_weight, random_state=random_state, **model_params)
    else:
        raise ValueError(f"알 수 없는 모델: {model_name}")

    return Pipeline([("pre", preprocessor), ("clf", clf)])


def _scores(y_true, y_pred, labels: list[str], positive_label: str) -> dict:
    return {
        "accuracy": accuracy_score(y_true, y_pred),
        "macro_f1": f1_score(y_true, y_pred, labels=labels, average="macro", zero_division=0),
        "high_recall": recall_score(y_true, y_pred, labels=[positive_label], average="macro", zero_division=0),
        "high_precision": precision_score(y_true, y_pred, labels=[positive_label], average="macro", zero_division=0),
    }


def split_data(df: pd.DataFrame, params: dict) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    target, split, seed = params["target"], params["split"], params["random_state"]
    holdout = split["val_size"] + split["test_size"]

    train, rest = train_test_split(df, test_size=holdout, stratify=df[target], random_state=seed)
    val, test = train_test_split(
        rest, test_size=split["test_size"] / holdout, stratify=rest[target], random_state=seed
    )
    for name, part in [("train", train), ("val", val), ("test", test)]:
        ratio = (part[target].value_counts(normalize=True).reindex(params["labels"]) * 100).round(1).to_dict()
        logger.info("%s: %d행, 등급 비율 %s", name, len(part), ratio)
    return train, val, test


def compare_models(train: pd.DataFrame, val: pd.DataFrame, params: dict) -> tuple[pd.DataFrame, dict]:
    target, labels, positive = params["target"], params["labels"], params["positive_label"]
    cols = _feature_columns(params)

    rows, matrices = [], {}
    for model_name, model_params in params["candidates"].items():
        for balanced in (False, True):
            weight = "balanced" if balanced else "none"
            model = _build_pipeline(model_name, balanced, params["features"], model_params, params["random_state"])
            model.fit(train[cols], train[target])
            pred = model.predict(val[cols])

            rows.append({"model": model_name, "class_weight": weight, **_scores(val[target], pred, labels, positive)})
            cm = confusion_matrix(val[target], pred, labels=labels)
            matrices[f"{model_name}|{weight}"] = {"labels": labels, "matrix": cm.tolist()}
            logger.info("%s / %s: %s", model_name, weight, {k: round(v, 3) for k, v in rows[-1].items() if k not in ("model", "class_weight")})

    comparison = pd.DataFrame(rows).sort_values("macro_f1", ascending=False).reset_index(drop=True)
    return comparison.round(4), matrices


def tune_final_model(
    train: pd.DataFrame, val: pd.DataFrame, comparison: pd.DataFrame, params: dict
) -> tuple[Pipeline, dict]:
    target, cols, seed = params["target"], _feature_columns(params), params["random_state"]
    best = comparison.iloc[0]
    model_name, balanced = best["model"], best["class_weight"] == "balanced"
    logger.info("튜닝 대상: %s / class_weight=%s (검증 Macro F1 %.4f)", model_name, best["class_weight"], best["macro_f1"])

    # 모델 선택에 쓴 검증셋까지 합쳐 CV로 튜닝하고, 테스트셋은 건드리지 않는다.
    train_val = pd.concat([train, val])
    base = _build_pipeline(model_name, balanced, params["features"], params["candidates"][model_name], seed)
    search = RandomizedSearchCV(
        base,
        param_distributions=params["tuning"]["search_space"][model_name],
        n_iter=params["tuning"]["n_iter"],
        scoring="f1_macro",
        cv=StratifiedKFold(n_splits=params["tuning"]["cv_folds"], shuffle=True, random_state=seed),
        random_state=seed,
        n_jobs=-1 if model_name != "random_forest" else 1,
        refit=True,
    )
    search.fit(train_val[cols], train_val[target])

    cv = pd.DataFrame(search.cv_results_)
    summary = {
        "model": model_name,
        "class_weight": best["class_weight"],
        "validation_macro_f1_before_tuning": float(best["macro_f1"]),
        "cv_folds": params["tuning"]["cv_folds"],
        "best_params": {k: (v if not isinstance(v, np.generic) else v.item()) for k, v in search.best_params_.items()},
        "cv_macro_f1_mean": float(search.best_score_),
        "cv_macro_f1_std": float(cv.loc[search.best_index_, "std_test_score"]),
    }
    logger.info("튜닝 결과: %s", summary)
    return search.best_estimator_, summary


def evaluate_test(model: Pipeline, test: pd.DataFrame, params: dict) -> dict:
    target, labels, positive = params["target"], params["labels"], params["positive_label"]
    pred = model.predict(test[_feature_columns(params)])

    metrics = {k: round(float(v), 4) for k, v in _scores(test[target], pred, labels, positive).items()}
    metrics["confusion_matrix"] = {
        "labels(행=실제, 열=예측)": labels,
        "matrix": confusion_matrix(test[target], pred, labels=labels).tolist(),
    }
    metrics["per_class"] = classification_report(test[target], pred, labels=labels, output_dict=True, zero_division=0)
    logger.info("테스트셋: %s", {k: v for k, v in metrics.items() if k not in ("confusion_matrix", "per_class")})
    return metrics


def explain_permutation(model: Pipeline, test: pd.DataFrame, params: dict) -> tuple[pd.DataFrame, plt.Figure]:
    cols = _feature_columns(params)
    result = permutation_importance(
        model,
        test[cols],
        test[params["target"]],
        scoring="f1_macro",
        n_repeats=params["explain"]["permutation_repeats"],
        random_state=params["random_state"],
        n_jobs=1,
    )
    importance = (
        pd.DataFrame({"feature": cols, "importance_mean": result.importances_mean, "importance_std": result.importances_std})
        .sort_values("importance_mean", ascending=False)
        .reset_index(drop=True)
    )

    fig, ax = plt.subplots(figsize=(8, 5))
    plot_df = importance.iloc[::-1]
    ax.barh(plot_df["feature"], plot_df["importance_mean"], xerr=plot_df["importance_std"], color="#4C72B0")
    ax.set_xlabel("Macro F1 감소량 (값을 섞었을 때)")
    ax.set_title("Permutation importance (테스트셋)")
    fig.tight_layout()
    return importance.round(5), fig


def explain_shap(model: Pipeline, test: pd.DataFrame, params: dict) -> tuple[plt.Figure, plt.Figure]:
    labels, positive = params["labels"], params["positive_label"]
    sample = test.sample(
        n=min(params["explain"]["shap_sample_size"], len(test)), random_state=params["random_state"]
    )[_feature_columns(params)]

    pre, clf = model.named_steps["pre"], model.named_steps["clf"]
    x = pd.DataFrame(pre.transform(sample), columns=pre.get_feature_names_out(), index=sample.index)

    if isinstance(clf, LogisticRegression):
        explainer = shap.LinearExplainer(clf, x)
    else:
        explainer = shap.TreeExplainer(clf)
    values = np.asarray(explainer.shap_values(x))
    # shap 버전에 따라 (클래스, 행, 변수) 또는 (행, 변수, 클래스)로 나온다.
    if values.shape[0] == len(clf.classes_) and values.shape[1] == len(x):
        values = np.moveaxis(values, 0, -1)
    class_index = {c: i for i, c in enumerate(clf.classes_)}

    shap.summary_plot(values[:, :, class_index[positive]], x, show=False, max_display=20)
    beeswarm = plt.gcf()
    beeswarm.suptitle(f"SHAP 요약: '{positive}' 등급 예측에 대한 기여", y=1.02)

    plt.figure()
    shap.summary_plot(
        [values[:, :, class_index[label]] for label in labels],
        x,
        plot_type="bar",
        class_names=labels,
        show=False,
        max_display=20,
    )
    bar = plt.gcf()
    bar.suptitle("SHAP 평균 |기여도| (등급별)", y=1.02)
    return beeswarm, bar


def explain_by_hours_bin(
    model: Pipeline, train: pd.DataFrame, val: pd.DataFrame, test: pd.DataFrame, params: dict
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """사용시간 구간을 고정했을 때 나머지 변수가 등급 예측에 얼마나 기여하는지 본다.

    - 전체 모델 vs 사용시간만 쓰는 모델의 구간별 Macro F1 차이 = 나머지 변수의 추가 기여
    - 구간 내부 permutation importance = 사용시간이 거의 고정된 상태에서 어떤 변수가 예측을 움직이는지
    """
    target, labels, positive, seed = params["target"], params["labels"], params["positive_label"], params["random_state"]
    explain = params["explain"]
    hours = explain["hours_column"]
    cols = _feature_columns(params)

    # 같은 종류·같은 하이퍼파라미터로 사용시간 하나만 넣은 비교용 모델
    hours_only = Pipeline([
        ("pre", ColumnTransformer([("num", StandardScaler(), [hours])])),
        ("clf", clone(model.named_steps["clf"])),
    ])
    train_val = pd.concat([train, val])
    hours_only.fit(train_val[[hours]], train_val[target])

    bins = pd.cut(test[hours], bins=explain["hours_bins"], labels=explain["hours_bin_labels"], include_lowest=True)
    summary_rows, importance_rows = [], []
    for bin_label in explain["hours_bin_labels"]:
        part = test[bins == bin_label]
        if part.empty:
            continue
        full_pred = model.predict(part[cols])
        hours_pred = hours_only.predict(part[[hours]])
        # 구간에 없는 등급까지 평균에 넣으면 Macro F1이 인위적으로 깎이므로 실제 있는 등급만 평균낸다.
        present = [label for label in labels if (part[target] == label).any()]
        full = _scores(part[target], full_pred, present, positive)
        only = _scores(part[target], hours_pred, present, positive)
        ratio = (part[target].value_counts(normalize=True).reindex(labels, fill_value=0) * 100).round(1)

        summary_rows.append({
            "사용시간_구간": bin_label,
            "n": len(part),
            **{f"{label}_비율(%)": ratio[label] for label in labels},
            "정확도_전체모델": full["accuracy"],
            "정확도_사용시간만": only["accuracy"],
            "macro_f1_전체모델": full["macro_f1"],
            "macro_f1_사용시간만": only["macro_f1"],
            "macro_f1_추가기여": full["macro_f1"] - only["macro_f1"],
            "높음_재현율_전체모델": full["high_recall"],
            "높음_재현율_사용시간만": only["high_recall"],
        })

        result = permutation_importance(
            model, part[cols], part[target], scoring="f1_macro",
            n_repeats=explain["permutation_repeats"], random_state=seed, n_jobs=1,
        )
        for feature, mean, std in zip(cols, result.importances_mean, result.importances_std):
            importance_rows.append({"사용시간_구간": bin_label, "feature": feature, "importance_mean": mean, "importance_std": std})

    summary = pd.DataFrame(summary_rows).round(4)
    importance = (
        pd.DataFrame(importance_rows)
        .sort_values(["사용시간_구간", "importance_mean"], ascending=[True, False])
        .round(5)
    )
    logger.info("사용시간 구간별 요약:\n%s", summary.to_string(index=False))
    return summary, importance
