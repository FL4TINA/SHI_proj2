"""회귀 검사용 독립 모델 설정. 실제 사용자 모델/설정에는 적용하지 않는다."""
from pathlib import Path
import yaml


def small_comparison_settings(project):
    """임시 프로젝트에서만 모델별 탐색량을 줄여 실제 학습 검사를 빠르게 한다."""
    settings = {
        "logistic": {"max_iter": 300, "C": [1.]},
        "random_forest": {"n_estimators": 8, "min_samples_leaf": [2], "max_features": ["sqrt"]},
        "xgboost": {"n_estimators": 30, "early_stopping_rounds": 5, "trials": 1, "max_depth": [4], "learning_rate": [.05], "reg_lambda": [1.]},
        "catboost": {"iterations": 30, "early_stopping_rounds": 5, "trials": 1, "depth": [4], "learning_rate": [.05], "l2_leaf_reg": [3.]},
        "lightgbm_tuned": {"n_estimators": 30, "early_stopping_rounds": 5, "subsample": .8, "trials": 1, "num_leaves": [7], "min_child_samples": [2], "learning_rate": [.05], "colsample_bytree": [.8], "reg_lambda": [0.]},
    }
    for model, values in settings.items():
        path = Path(project) / "conf/base" / ("parameters_comparison_" + model + ".yml")
        path.write_text(yaml.safe_dump({"comparison_" + model: values}))
