"""
This is a boilerplate pipeline 'data_processing'
generated using Kedro 0.19.15
"""

from kedro.pipeline import node, Pipeline, pipeline  # noqa

from .nodes import prepare_experiment_data


def create_pipeline(**kwargs) -> Pipeline:
    return pipeline([
        node(
            prepare_experiment_data,
            inputs=["bastani_raw", "params:experiment_data"],
            outputs=["experiment_data", "experiment_summary"],
            name="prepare_experiment_data_node",
        ),
    ])
