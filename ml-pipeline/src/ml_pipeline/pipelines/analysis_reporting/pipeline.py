"""분석 영역 연결도. 캐시·후보가 이미 저장되어 있으면 BGE를 다시 실행하지 않는다."""
from kedro.pipeline import Pipeline
from ml_pipeline.visualization import role_node as Node
from .nodes import analyze_full_data, tune_comparison_models, evaluate_comparison_models, create_research_report


def create_eda_pipeline():
    """전처리 완료 표 → 전체 EDA JSON·그림/표 폴더. 웹 표본 분석보다 넓은 전체 분석이다."""
    return Pipeline([
        # 받는 것: 전체 전처리 표와 컬럼 연결 설정. 만드는 것: 전체 통계와 1~6번 그림.
        Node(analyze_full_data, ["shop_qa_clean", "params:data_processing", "params:analysis"],
             ["eda_summary", "eda_report"], name="analyze_full_data"),
    ])


def create_comparison_pipeline():
    """T/val로 비교 모델 선택 → test에서만 최종 평가. 두 작업의 입력을 나누어 시험 누수를 막는다."""
    return Pipeline([
        # test는 이 학습 노드의 입력에 없다. 연구 모델은 서비스 모델과 다른 경로에 저장한다.
        # 모델마다 독립 설정을 꽂는다. 공통 목표/정답 자료는 그대로 유지한다.
        Node(tune_comparison_models, ["train_candidates", "val_candidates", "verifier_model", "params:comparison", "params:verifier",
             "params:comparison_logistic", "params:comparison_random_forest", "params:comparison_xgboost",
             "params:comparison_catboost", "params:comparison_lightgbm_tuned"],
             ["comparison_models", "comparison_selection", "comparison_tuning", "comparison_val_curves"], name="tune_comparison_models"),
        # 이미 선택한 모델/통과선에 최종 시험지만 적용하여 비교표를 만든다.
        Node(evaluate_comparison_models, ["comparison_models", "comparison_selection", "test_candidates"],
             ["model_comparison", "model_ablation", "model_importance"], name="evaluate_comparison_models"),
    ])


def create_report_pipeline():
    """EDA·모델 비교·서비스 평가 → Markdown·중요도 그림·사람 검토 CSV·비용 가정."""
    return Pipeline([
        # 숫자는 저장된 실제 결과에서 가져온다. 사람 판단은 비워 두어 팀원이 검토하게 한다.
        Node(create_research_report, ["eda_summary", "model_comparison", "model_ablation", "model_importance", "test_scored", "model_build_data", "cache_entries", "thresholds", "test_metrics", "test_category_rates", "params:reporting"],
             "experiment_report", name="create_research_report"),
    ])


def create_pipeline(**kwargs):
    """저장된 전처리·후보·서비스 모델로 EDA, 비교 학습, 최종 보고서를 모두 만든다."""
    return create_eda_pipeline() + create_comparison_pipeline() + create_report_pipeline()
