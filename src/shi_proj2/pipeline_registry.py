"""Register pipelines available to the Kedro CLI."""

from kedro.pipeline import Pipeline

from shi_proj2.pipelines.data_overview.pipeline import create_pipeline


def register_pipelines() -> dict[str, Pipeline]:
    overview = create_pipeline()
    return {"__default__": overview, "data_overview": overview}
