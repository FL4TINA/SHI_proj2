"""모델마다 다른 학습 조건을 읽고 검사한다. 공통 시험지와 모델 설정을 구분한다."""
from copy import deepcopy
import math

# (화면 설명, 값 종류, 최솟값, 최댓값). 후보 목록은 쉼표로 입력한다.
SCHEMA = {
    "lightgbm_base": {
        "learning_rate": ("학습률", "float", .001, .5),
        "n_estimators": ("최대 학습 회차", "int", 10, 5000),
        "num_leaves": ("최대 잎 수", "int", 2, 255),
        "min_child_samples": ("잎의 최소 표본", "int", 1, 2000),
        "early_stopping_rounds": ("개선 없을 때 기다릴 회차", "int", 1, 1000),
    },
    "logistic": {
        "max_iter": ("최대 최적화 반복", "int", 10, 10000),
        "C": ("규제 강도 C 후보 · 작을수록 강한 규제", "floats", .000001, 1000000),
    },
    "random_forest": {
        "n_estimators": ("독립 나무 개수", "int", 1, 5000),
        "min_samples_leaf": ("잎의 최소 표본 후보", "ints", 1, 2000),
        "max_features": ("나무가 볼 특징 후보 · sqrt, log2 또는 비율", "features", .001, 1.),
    },
    "xgboost": {
        "n_estimators": ("최대 부스팅 회차", "int", 1, 5000),
        "early_stopping_rounds": ("개선 없을 때 기다릴 회차", "int", 1, 1000),
        "trials": ("시험할 설정 조합 수", "int", 1, 100),
        "max_depth": ("나무 깊이 후보", "ints", 1, 16),
        "learning_rate": ("학습률 후보", "floats", .001, .5),
        "reg_lambda": ("L2 규제 후보", "floats", 0., 1000.),
    },
    "catboost": {
        "iterations": ("최대 부스팅 회차", "int", 1, 5000),
        "early_stopping_rounds": ("개선 없을 때 기다릴 회차", "int", 1, 1000),
        "trials": ("시험할 설정 조합 수", "int", 1, 100),
        "depth": ("나무 깊이 후보", "ints", 1, 16),
        "learning_rate": ("학습률 후보", "floats", .001, .5),
        "l2_leaf_reg": ("잎의 L2 규제 후보", "floats", 0., 1000.),
    },
    "lightgbm_tuned": {
        "n_estimators": ("최대 부스팅 회차", "int", 1, 5000),
        "early_stopping_rounds": ("개선 없을 때 기다릴 회차", "int", 1, 1000),
        "trials": ("시험할 설정 조합 수", "int", 1, 100),
        "subsample": ("반복별 학습 행 사용 비율", "float", .001, 1.),
        "num_leaves": ("최대 잎 수 후보", "ints", 2, 255),
        "min_child_samples": ("잎의 최소 표본 후보", "ints", 1, 2000),
        "learning_rate": ("학습률 후보", "floats", .001, .5),
        "colsample_bytree": ("나무별 특징 사용 비율 후보", "floats", .001, 1.),
        "reg_lambda": ("L2 규제 후보", "floats", 0., 1000.),
    },
}
LABELS = {"lightgbm_base": "LightGBM 기본", "logistic": "로지스틱 회귀", "random_forest": "랜덤포레스트",
          "xgboost": "XGBoost", "catboost": "CatBoost", "lightgbm_tuned": "LightGBM 튜닝"}


def validate_model_settings(proposed):
    """허용한 모델/설정만 받는다. 숫자 후보와 나무 특징 선택도 실행 전에 검사한다."""
    if not isinstance(proposed, dict) or set(proposed) - set(SCHEMA):
        raise ValueError("모델별 설정 이름을 확인하세요.")
    result = deepcopy(proposed)
    for model, values in proposed.items():
        if not isinstance(values, dict) or set(values) - set(SCHEMA[model]):
            raise ValueError(f"{LABELS[model]}의 설정 항목을 확인하세요.")
        for key, value in values.items():
            _label, kind, low, high = SCHEMA[model][key]
            items = value if kind in {"ints", "floats", "features"} else [value]
            if not isinstance(items, list) or not 1 <= len(items) <= 20:
                raise ValueError(f"{LABELS[model]}.{key}: 후보를 1~20개 입력하세요.")
            for item in items:
                if kind == "features" and isinstance(item, str) and item in {"sqrt", "log2"}:
                    continue
                if (type(item) not in (int, float) or not math.isfinite(item) or not low <= item <= high
                        or kind in {"int", "ints"} and int(item) != item):
                    raise ValueError(f"{LABELS[model]}.{key}: {low}~{high} 범위의 설정을 입력하세요.")
            # 정수 반복 횟수는 int로 전달한다. RF의 숫자 max_features는 특징 개수가 아닌 비율이다.
            if kind in {"int", "float"}:
                result[model][key] = int(value) if kind == "int" else float(value)
            else:
                result[model][key] = [item if isinstance(item, str) else int(item) if kind == "ints" else float(item) for item in items]
    return result


def comparison_defaults(config, verifier):
    """옛 직접 호출의 설정도 읽되 부스팅 반복 상한은 모델마다 독립적으로 둔다."""
    return {
        "logistic": {"max_iter": 3000, "C": config.get("logistic_c", [.01, .1, 1., 10.])},
        "random_forest": {"n_estimators": config.get("forest_trees", 300), "min_samples_leaf": config.get("forest_min_leaf", [5, 20, 50]), "max_features": config.get("forest_max_features", ["sqrt", .5])},
        "xgboost": {"n_estimators": 2000, "early_stopping_rounds": 100, "trials": config.get("xgboost_trials", 4), **config.get("xgboost_space", {"max_depth": [4, 6], "learning_rate": [.05, .1], "reg_lambda": [1., 5.]})},
        "catboost": {"iterations": 2000, "early_stopping_rounds": 100, "trials": config.get("catboost_trials", 4), **config.get("catboost_space", {"depth": [4, 6], "learning_rate": [.05, .1], "l2_leaf_reg": [3., 5.]})},
        "lightgbm_tuned": {"n_estimators": 2000, "early_stopping_rounds": 100, "subsample": .8, "trials": config.get("lightgbm_trials", 16), **config.get("lightgbm_space", {"num_leaves": [15, 31, 63, 127], "min_child_samples": [20, 50, 100, 200], "learning_rate": [.03, .05, .1], "colsample_bytree": [.5, .8, 1.], "reg_lambda": [0., 1., 5.]})},
    }


def model_defaults(parameters, profile="report"):
    """기본 LGB와 독립 모델 YAML을 화면에 제공한다. 간단 탐색은 기본 조합 수만 줄인다."""
    values = comparison_defaults(parameters["comparison"], parameters["verifier"])
    for model in values:
        values[model].update(parameters.get("comparison_" + model, {}))
    values["lightgbm_base"] = {key: parameters["verifier"][key] for key in SCHEMA["lightgbm_base"]}
    if profile == "quick":
        values["logistic"]["C"] = [.1, 1.]
        values["random_forest"].update(n_estimators=100, min_samples_leaf=[10, 30], max_features=["sqrt"])
        for model, limit in (("xgboost", 2), ("catboost", 2), ("lightgbm_tuned", 4)):
            values[model]["trials"] = min(values[model]["trials"], limit)
    return deepcopy(values)


def field_descriptions():
    """필드 설명만 브라우저에 전달한다. Python 코드나 비밀값은 전달하지 않는다."""
    return {model: {"label": LABELS[model], "fields": {key: dict(label=label, kind=kind, min=low, max=high)
            for key, (label, kind, low, high) in fields.items()}} for model, fields in SCHEMA.items()}
