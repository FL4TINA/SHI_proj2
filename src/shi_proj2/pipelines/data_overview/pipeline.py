"""Connect the CSV catalog entry to the summary report."""

from kedro.pipeline import Node, Pipeline

from .nodes import summarize_dataset


def create_pipeline() -> Pipeline:
    return Pipeline(
        [
            Node(
                func=summarize_dataset,
                inputs=["student_impact", "params:summary_columns"],
                outputs="dataset_summary",
                name="summarize_student_impact",
            )
        ]
    )
