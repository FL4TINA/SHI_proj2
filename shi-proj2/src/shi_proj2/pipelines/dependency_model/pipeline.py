"""
This is a boilerplate pipeline 'dependency_model'
generated using Kedro 0.19.15
"""

from kedro.pipeline import node, Pipeline, pipeline  # noqa

from .nodes import (
    compare_models,
    evaluate_test,
    explain_by_hours_bin,
    explain_permutation,
    explain_shap,
    split_data,
    tune_final_model,
)


def create_pipeline(**kwargs) -> Pipeline:
    return pipeline([
        node(
            split_data,
            inputs=["dependency_model_input", "params:dependency_model"],
            outputs=["dependency_train", "dependency_val", "dependency_test"],
            name="split_data_node",
        ),
        node(
            compare_models,
            inputs=["dependency_train", "dependency_val", "params:dependency_model"],
            outputs=["dependency_model_comparison", "dependency_confusion_matrices"],
            name="compare_models_node",
        ),
        node(
            tune_final_model,
            inputs=["dependency_train", "dependency_val", "dependency_model_comparison", "params:dependency_model"],
            outputs=["model_dependency", "dependency_tuning_summary"],
            name="tune_final_model_node",
        ),
        node(
            evaluate_test,
            inputs=["model_dependency", "dependency_test", "params:dependency_model"],
            outputs="dependency_test_metrics",
            name="evaluate_test_node",
        ),
        node(
            explain_permutation,
            inputs=["model_dependency", "dependency_test", "params:dependency_model"],
            outputs=["dependency_permutation_importance", "dependency_permutation_importance_plot"],
            name="explain_permutation_node",
        ),
        node(
            explain_shap,
            inputs=["model_dependency", "dependency_test", "params:dependency_model"],
            outputs=["dependency_shap_summary_plot", "dependency_shap_bar_plot"],
            name="explain_shap_node",
        ),
        node(
            explain_by_hours_bin,
            inputs=["model_dependency", "dependency_train", "dependency_val", "dependency_test", "params:dependency_model"],
            outputs=["dependency_hours_bin_summary", "dependency_hours_bin_importance"],
            name="explain_by_hours_bin_node",
        ),
    ])
