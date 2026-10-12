"""학습 작업의 공통 상태. 오래된 대기 기록도 새 실행기에서 조회·중지·복구할 수 있게 한다."""
QUEUED_STATUSES = frozenset({
    "queued", "queued_compare", "queued_models", "queued_model_settings", "queued_model_selection",
    "queued_composite_candidates", "queued_qa20261008", "queued_embedding_source",
    "queued_structures", "queued_preprocessing_rules", "queued_parameter_sweep",
})
ACTIVE_STATUSES = QUEUED_STATUSES | {"running"}
WORKER_CAPABILITIES = (
    "fast_training", "architecture_comparison", "seven_model_comparison", "model_specific_settings",
    "model_selection", "composite_candidates", "composite_structures", "qa_20261008",
    "embedding_sources", "preprocessing_rules", "parameter_sweep", "full",
)


def queue_for(request, custom_preprocessing=False):
    """옛 실행기가 새 설정을 무시하고 실행하지 않도록 기능별 대기 이름을 고른다."""
    if request["mode"] == "sweep":
        return "queued_parameter_sweep"
    if custom_preprocessing:
        return "queued_preprocessing_rules"
    if "composite_search" in request:
        return "queued_structures"
    if request["mode"] == "full":
        return "queued_embedding_source"
    return "queued_qa20261008"
