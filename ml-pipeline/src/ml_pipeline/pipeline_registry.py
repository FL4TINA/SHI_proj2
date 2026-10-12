"""실행할 파이프라인 이름을 등록한다.
각 영역의 노드 연결을 합쳐 전처리만, 모델 단계만, 전체 실행을 선택할 수 있게 한다."""
from __future__ import annotations

from kedro.pipeline import Pipeline

from ml_pipeline.pipelines.cache_building import create_pipeline as cache_pipeline
from ml_pipeline.pipelines.data_processing import create_pipeline as processing_pipeline
from ml_pipeline.pipelines.evaluation import create_pipeline as evaluation_pipeline
from ml_pipeline.pipelines.analysis_reporting import (create_pipeline as research_pipeline, create_eda_pipeline, create_comparison_pipeline, create_report_pipeline)
from ml_pipeline.pipelines.parameter_sweep import create_pipeline as sweep_pipeline
from ml_pipeline.pipelines.verifier_training import create_pipeline as verifier_pipeline


def register_pipelines() -> dict[str, Pipeline]:
    """실행할 수 있는 파이프라인 이름과 연결도를 등록한다.
    
    parameter_sweep: 같은 T/val 후보로 숫자 하나를 점차 바꿔 모든 값의 성능을 비교한다.
    data_processing: 원천 대화를 전처리한 표로 만든다.
    cache_building: 문장을 임베딩하고 재사용할 문의·답변 캐시를 만든다.
    verifier_training: 의도가 맞는 재사용 후보를 구별하는 모델을 학습한다.
    evaluation: 검증으로 기준을 정하고 테스트로 성능을 보고한다.
    model_training: 위의 캐시 구성 + 판단 모델 학습 + 평가를 순서대로 합친 별명이다.
    research: 저장된 결과로 전체 EDA·모델 비교·특징 제거·보고서를 만든다.
    full / __default__: 전처리부터 research 보고서까지 완성한다.
    
    파이프라인의 +는 계산 결과를 더하는 것이 아니라 여러 노드 연결도를 하나로 합친다.
    model_training은 별도 폴더 이름이 아니라 여기에서 만든 조합이다."""
    # 자동 폴더 검색에만 맡기지 않고, model_training 같은 조합 이름도 직접 등록한다.
    pipelines = {
        "data_processing": processing_pipeline(),
        "cache_building": cache_pipeline(),
        "verifier_training": verifier_pipeline(),
        "evaluation": evaluation_pipeline(),
    }
    pipelines["model_training"] = (
        pipelines["cache_building"] + pipelines["verifier_training"] + pipelines["evaluation"]
    )
    # 웹의 빠른 비교: 기존 train/val/test 후보 특징을 그대로 쓰고 판단 모델·평가만 다시 계산한다.
    # BGE와 캐시를 새로 만드는 노드 09는 제외한다. 전처리/표본을 바꾸는 실험은 full로 실행한다.
    pipelines["fast_training"] = Pipeline([
        node for node in pipelines["verifier_training"].nodes
        if node.func.__name__ != "prepare_verifier_candidates"
    ]) + pipelines["evaluation"]
    # 저장된 중간 결과로 필요한 분석만 다시 실행할 수 있는 별명이다.
    pipelines["eda"] = create_eda_pipeline()
    pipelines["model_comparison"] = create_comparison_pipeline()
    # 캐시/후보는 그대로 쓰면서 단일 모델·앙상블·캐스케이드를 같은 시험지로 비교한다.
    pipelines["architecture_comparison"] = pipelines["fast_training"] + pipelines["model_comparison"]
    pipelines["parameter_sweep"] = sweep_pipeline()
    pipelines["reporting"] = create_report_pipeline()
    pipelines["research"] = research_pipeline()
    # 전체 실행은 보고서까지 완성한다. model_training은 기존 핵심 학습 흐름을 유지한다.
    pipelines["full"] = pipelines["data_processing"] + pipelines["model_training"] + pipelines["research"]
    pipelines["__default__"] = pipelines["full"]
    return pipelines
