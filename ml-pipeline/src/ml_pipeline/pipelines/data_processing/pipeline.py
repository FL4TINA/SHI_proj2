"""Kedro 작업을 연결하는 파이프라인 정의.
실제 함수 계산은 같은 폴더의 nodes.py에서 확인한다."""

from kedro.pipeline import Pipeline
from ml_pipeline.visualization import role_node as Node

from .nodes import clean_intent_batches, load_shop_csvs, stream_shop_qa_with_audit


def create_pipeline(**kwargs) -> Pipeline:
    """[연결도] 원천 확인 → 전체 문의·답변 짝짓기 → 의도와 결과 컬럼 정리.
    
    Node의 첫 항목은 실행할 함수, inputs는 받는 자료 이름, outputs는 내놓는 자료 이름이다.
    params:로 시작하는 입력은 YAML에 적은 설정이며 대화 데이터 자체가 아니다.
    입출력 이름이 같은 노드끼리 Kedro가 연결하여 필요한 순서대로 실행한다.
    실제 계산은 nodes.py, 결과 저장 경로는 conf/base/catalog.yml에서 정한다."""
    # 앞 노드의 outputs와 다음 노드의 inputs가 같은 이름이면 Kedro가 연결한다.
    return Pipeline([
        # 01. 원천 확인: CSV의 컬럼 이름을 읽어 필요한 항목이 있는지 검사한다.
        # 받는 것: 원천 폴더 위치 + CSV 형식·전처리 설정. params:는 YAML의 설정값이다.
        # 내놓는 것: 원천 파일 목록 raw_shop_csvs. 대화 내용 전체를 아직 펼치지 않는다.
        Node(
            load_shop_csvs,
            inputs=["params:data_processing.raw_shop_dir", "params:data_processing"],
            outputs="raw_shop_csvs",
            name="load_shop_csvs",
        ),
        # 02. 짝짓기: 같은 QA번호의 Q와 후속 A에 선택한 묶기·중복 규칙을 적용한다.
        # 받는 것: 위에서 확인한 파일 목록 + 전처리 설정.
        # 내놓는 것: 문의·답변 표 shop_qa와 품질 집계 preprocessing_quality. 작은 묶음씩 저장한다.
        # name은 역할 설명에 쓰는 식별자다. 실제 실행 함수는 stream_shop_qa_with_audit다.
        Node(
            stream_shop_qa_with_audit,
            inputs=["raw_shop_csvs", "params:data_processing"],
            outputs=["shop_qa", "preprocessing_quality"],
            name="prepare_shop_qa",
        ),
        # 03. 이름표 정리: 의도 통합표를 적용하고, 설정한 컬럼 변경·추가를 반영한다.
        # 받는 것: 문의·답변 표 + 의도 이름 대응표 intent_merge + 전처리 설정.
        # 내놓는 것: 모델 단계에서 읽을 전처리 결과 shop_qa_clean.
        Node(
            clean_intent_batches,
            inputs=["shop_qa", "intent_merge", "params:data_processing"],
            outputs="shop_qa_clean",
            name="clean_intents",
        ),
    ])
