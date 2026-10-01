"""
This is a boilerplate pipeline 'data_processing'
generated using Kedro 0.19.15
"""

from kedro.pipeline import node, Pipeline, pipeline  # noqa

from .nodes import make_dependency_target, translate_columns


def create_pipeline(**kwargs) -> Pipeline:
    return pipeline([
        node(translate_columns, inputs=["student_raw", "params:column_map"], outputs="student_ko", name="translate_columns_node"),
        node(
            make_dependency_target,
            inputs=["student_ko", "params:dependency_target"],
            outputs=["dependency_model_input", "dependency_target_distribution"],
            name="make_dependency_target_node",
        ),
    ])
