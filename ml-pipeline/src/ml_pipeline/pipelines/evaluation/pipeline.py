"""Kedro 작업을 연결하는 파이프라인 정의.
실제 함수 계산은 같은 폴더의 nodes.py에서 확인한다."""
from kedro.pipeline import Pipeline
from ml_pipeline.visualization import role_node as Node

from .nodes import evaluate_cache_verifier, select_cache_threshold, build_backend_simulation


def create_pipeline(**kwargs):
    """[연결도] 검증 자료로 통과선 선택 → 테스트 자료로 최종 평가.
    
    첫 노드는 val_scored를 읽어 thresholds를 만든다.
    둘째 노드는 test_scored와 이미 정한 thresholds를 받아 최종 보고서를 만든다.
    기준을 고를 자료와 마지막 성능을 잴 자료를 구분한 연결도다."""
    # 앞 노드의 outputs와 다음 노드의 inputs가 같은 이름이면 Kedro가 연결한다.
    return Pipeline([
        # 12. 통과선 선택: 검증 자료에서 목표 의도 일치율을 만족하는 기준을 고른다.
        # 받는 것: 검증 점수 val_scored + 캐시 + 목표 정밀도 등의 설정.
        # 내놓는 것: 방법별 채택 기준 thresholds + 기준별 검증 성능표 val_curves.
        # 예: 검증 의도 일치율 95% 이상인 기준 중 가장 많은 문의를 채택하는 것을 고른다.
        Node(select_cache_threshold, ["val_scored", "cache_entries", "params:verifier"],
             ["thresholds", "val_curves"], name="select_cache_threshold"),
        # 13. 최종 시험: 고른 통과선을 테스트 자료에 그대로 적용해 성능을 확인한다.
        # 받는 것: 테스트 점수 test_scored + 캐시 + 선택한 기준 + 모델 학습 기록.
        # 내놓는 것: 전체 평가 요약 + 방법별 비교 + 카테고리별 성능표.
        # 테스트 결과를 보고 통과선을 다시 고르는 단계가 아니다.
        Node(evaluate_cache_verifier, ["test_scored", "cache_entries", "thresholds", "verifier_metadata"],
             ["test_metrics", "test_comparison", "test_category_rates"], name="evaluate_cache_verifier"),
        # 백엔드 시뮬레이션에 전달할 실제 validation 곡선. 모델 기준은 바꾸지 않는다.
        # 고객 원문 대신 숫자와 학습 근거만 data/08_reporting/backend/에 저장한다.
        Node(build_backend_simulation, ['val_scored', 'thresholds', 'verifier_metadata'],
             'backend_simulation', name='build_backend_simulation'),
    ])
