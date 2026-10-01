"""
This is a boilerplate pipeline 'causal_analysis'
generated using Kedro 0.19.15
"""

from kedro.pipeline import node, Pipeline, pipeline  # noqa

from .nodes import (
    estimate_heterogeneous_effects,
    estimate_treatment_effects,
    plot_treatment_effects,
    summarize_group_means,
)


def create_pipeline(**kwargs) -> Pipeline:
    return pipeline([
        node(
            estimate_treatment_effects,
            inputs=["experiment_data", "params:causal_analysis"],
            outputs="treatment_effects",
            name="estimate_treatment_effects_node",
        ),
        node(
            plot_treatment_effects,
            inputs=["treatment_effects", "params:causal_analysis"],
            outputs="treatment_effects_plot",
            name="plot_treatment_effects_node",
        ),
        node(
            estimate_heterogeneous_effects,
            inputs=["experiment_data", "params:causal_analysis"],
            outputs="heterogeneous_effects",
            name="estimate_heterogeneous_effects_node",
        ),
        node(
            summarize_group_means,
            inputs="experiment_data",
            outputs="group_means",
            name="summarize_group_means_node",
        ),
    ])
