"""스윕은 저장된 T/val만 사용한다. 전처리·BGE·서비스 모델 재학습·test 평가는 연결하지 않는다."""
from kedro.pipeline import Pipeline
from ml_pipeline.visualization import role_node as Node
from .nodes import run_parameter_sweep, create_sweep_report


def create_pipeline(**kwargs):
    """범위의 모든 값 학습·검증 → 표·그림 보관. test가 입력에 없는 것을 확인할 수 있다."""
    return Pipeline([
        Node(run_parameter_sweep, ["train_candidates", "val_candidates", "params:parameter_sweep", "params:verifier",
             "params:comparison_logistic", "params:comparison_random_forest", "params:comparison_xgboost",
             "params:comparison_catboost", "params:comparison_lightgbm_tuned"],
             ["parameter_sweep_results", "parameter_sweep_summary"], name="run_parameter_sweep"),
        Node(create_sweep_report, ["parameter_sweep_results", "parameter_sweep_summary"],
             "parameter_sweep_report", name="create_sweep_report"),
    ])
