"""Kedro 작업을 연결하는 파이프라인 정의.
실제 함수 계산은 같은 폴더의 nodes.py에서 확인한다."""
from kedro.pipeline import Pipeline
from ml_pipeline.visualization import role_node as Node

from .nodes import (
    build_semantic_cache, cluster_cache, correct_cache_templates,
    embed_cache_inputs, select_model_data,
    record_cache_provenance,
)


def create_pipeline(**kwargs):
    """[연결도] 모델용 자료 선택 → 문의·답변 임베딩 → 군집화 → 캐시 구성 → 문구 교정.
    
    한 노드에서 출력이 여러 개면 함수가 반환하는 순서와 이름의 순서가 같아야 한다.
    예: embed_cache_inputs는 문의 벡터를 먼저, 답변 벡터를 다음으로 반환한다.
    이 파일은 자료를 연결하며, 실제 계산과 쉬운 설명은 같은 폴더의 nodes.py에 있다."""
    # 앞 노드의 outputs와 다음 노드의 inputs가 같은 이름이면 Kedro가 연결한다.
    return Pipeline([
        # 04. 자료 선택: 캐시 구성·판단 학습·기준 선택·최종 평가용 표를 각각 준비한다.
        # 받는 것: 전처리 결과 + 표본 선택 설정 + 바뀐 컬럼 이름을 연결할 전처리 설정 + 교정표.
        # 먼저 교정표 충돌을 검사하고, 통과한 다음 임베딩용 자료를 고른다.
        # 내놓는 것: build/train/val/test 표 4개 + 선택한 행 수·상담 수 기록.
        # 입력 목록의 순서는 함수 인자 순서이고, 출력 목록은 함수의 반환 순서다.
        Node(select_model_data, ["shop_qa_clean", "params:model_data", "params:data_processing", "template_fixes"],
             ["model_build_data", "model_verifier_train", "model_val_data", "model_test_data", "sample_manifest"],
             name="select_model_data"),
        # 05. 임베딩: 문의와 답변 틀을 BGE로 숫자 벡터로 바꾼다.
        # 받는 것: 캐시 구성용 표본 + BGE 모델·장치·배치 크기 설정.
        # 내놓는 것: 문의 벡터, 답변 벡터 순서. 이미 학습된 BGE를 이용한다.
        Node(embed_cache_inputs, ["model_build_data", "params:embedding"],
             ["build_question_embeddings", "build_reply_embeddings"], name="embed_cache_inputs"),
        # 06. 군집화: 숫자로 바꾼 문의들 중 비슷한 것을 같은 묶음으로 모은다.
        # 받는 것: 캐시 구성용 표본 + 문의 벡터 + PCA·DBSCAN 설정.
        # 내놓는 것: 묶음 번호가 붙은 표 + PCA 모델 + 선택 설정 + 설정별 비교표.
        # 이 단계의 압축 벡터는 군집화에 쓰고, 다음 검색은 원래 BGE 벡터를 쓴다.
        Node(cluster_cache, ["model_build_data", "build_question_embeddings", "params:cache"],
             ["clustered_build_data", "pca_model", "dbscan_parameters", "dbscan_grid"], name="cluster_cache"),
        # 07. 캐시 구성: 각 문의 묶음에서 대표 문의와 기존 답변을 고른다.
        # 받는 것: 묶음 번호가 붙은 표 + 원래 문의 벡터 + 답변 벡터.
        # 내놓는 것: 대표 문의·답변 표 cache_entries_raw + 대표 문의 검색 벡터.
        # 새 문의가 오면 이 작은 자료집에서 가까운 기존 문의를 찾는다.
        Node(build_semantic_cache, ["clustered_build_data", "build_question_embeddings", "build_reply_embeddings"],
             ["cache_entries_raw", "cache_vectors"], name="build_semantic_cache"),
        # 08. 문구 교정: 대표 답변의 맞춤법·띄어쓰기와 등록한 수동 교정을 적용한다.
        # 받는 것: 교정 전 캐시 + 군집·추천 번호·원문·수정이 있는 교정표.
        # 내놓는 것: 최종 캐시 cache_entries + 실제 바뀐 문구 기록.
        Node(correct_cache_templates, ["cache_entries_raw", "template_fixes"],
             ["cache_entries", "template_changes"], name="correct_cache_templates"),
        # 전달 준비: 최종 캐시와 벡터의 행 순서/내용, 생성에 쓴 BGE 커밋을 기록한다.
        # 나중에 LightGBM만 재학습해도 이 생성 기록을 그대로 대조할 수 있다.
        Node(record_cache_provenance, ["cache_entries", "cache_vectors", "params:embedding"],
             "cache_provenance", name="record_cache_provenance"),
    ])
