"""
This is a boilerplate pipeline 'exam_models'
generated using Kedro 0.19.15
"""

from kedro.pipeline import node, Pipeline, pipeline  # noqa

from .nodes import (
    compare_models,
    evaluate_test,
    explain_permutation,
    predict_scenarios,
    split_by_student,
    tune_final_model,
)

SPLITS = ["model_input_train", "model_input_val", "model_input_test"]


def _model_nodes(key: str, task: str) -> list:
    """key: 데이터셋 접두어(score/grade), task: parameters의 하위 키(regression/classification)"""
    p, tp = "params:exam_models", f"params:exam_models.{task}"
    train, val, test = SPLITS
    model = f"model_exam_{key}"
    return [
        node(compare_models, [train, val, p, tp], f"{key}_model_comparison", name=f"{key}_compare_models_node"),
        node(
            tune_final_model,
            [train, val, f"{key}_model_comparison", p, tp],
            [model, f"{key}_tuning_summary"],
            name=f"{key}_tune_final_model_node",
        ),
        node(evaluate_test, [model, test, p, tp], f"{key}_test_metrics", name=f"{key}_evaluate_test_node"),
        node(
            explain_permutation,
            [model, test, p, tp],
            [f"{key}_permutation_importance", f"{key}_permutation_importance_plot"],
            name=f"{key}_explain_permutation_node",
        ),
        node(
            predict_scenarios,
            [model, f"{key}_test_metrics", p, tp],
            f"{key}_scenario_prediction",
            name=f"{key}_predict_scenarios_node",
        ),
    ]


def create_pipeline(**kwargs) -> Pipeline:
    return pipeline([
        node(split_by_student, ["experiment_data", "params:exam_models"], SPLITS, name="split_by_student_node"),
        *_model_nodes("score", "regression"),
        *_model_nodes("grade", "classification"),
    ])
