"""Kedro 작업을 연결하는 파이프라인 정의.
실제 함수 계산은 같은 폴더의 nodes.py에서 확인한다."""
from kedro.pipeline import Pipeline
from ml_pipeline.visualization import role_node as Node

from .nodes import prepare_verifier_candidates, score_cache_candidates, train_cache_verifier


def create_pipeline(**kwargs):
    """[연결도] 후보·특징 생성 → LightGBM 학습 → 검증·테스트에 점수 붙이기.
    
    학습 노드는 train_candidates만 받아 모델을 만들고, 점수 계산 노드는 val/test를 받는다.
    시험 자료를 모델 학습에 섞지 않도록 입력을 구분한 연결도다.
    노드 설명과 실제 계산은 같은 폴더의 nodes.py에서 확인한다."""
    # 앞 노드의 outputs와 다음 노드의 inputs가 같은 이름이면 Kedro가 연결한다.
    return Pipeline([
        # 09. 후보 준비: 문의마다 가까운 캐시를 찾고 비교 특징 11개를 만든다.
        # 받는 것: 학습/검증/테스트 문의 + 캐시 표·벡터 + BGE·후보 검색 설정.
        # 내놓는 것: train/val/test의 후보 표 3개. 세 역할의 자료는 섞지 않는다.
        # 특징은 판단 재료이고, 의도 일치 정답 y는 특징에 넣지 않는다.
        Node(prepare_verifier_candidates,
             ["model_verifier_train", "model_val_data", "model_test_data", "cache_entries", "cache_vectors", "params:embedding", "params:verifier"],
             ["train_candidates", "val_candidates", "test_candidates"], name="prepare_verifier_candidates"),
        # 10. 판단 모델 학습: 후보의 의도가 맞는지를 LightGBM이 구별하도록 배운다.
        # 받는 것: 학습 후보 + LightGBM/BGE 설정 + 캐시 표·벡터.
        # 캐시 표·벡터는 전달 지문 기록용이며 모델은 train_candidates만으로 공부한다.
        # 내놓는 것: 학습 모델 verifier_model + 특징·학습 행 수 등의 기록.
        # 여기에 검증·테스트 후보를 학습 입력으로 넘기지 않는다.
        Node(train_cache_verifier, ["train_candidates", "params:verifier", "params:embedding", "cache_entries", "cache_vectors", "cache_provenance"],
             ["verifier_model", "verifier_metadata"], name="train_cache_verifier"),
        # 11. 점수 계산: 학습한 모델로 검증·테스트 후보의 의도 일치 점수를 계산한다.
        # 받는 것: 학습 모델 + 검증 후보 + 테스트 후보.
        # 내놓는 것: 점수 p가 붙은 val_scored와 test_scored. 모델을 재학습하지 않는다.
        Node(score_cache_candidates, ["verifier_model", "val_candidates", "test_candidates"],
             ["val_scored", "test_scored"], name="score_cache_candidates"),
    ])
