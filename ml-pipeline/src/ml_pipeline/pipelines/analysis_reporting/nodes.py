"""05 분석 영역의 노드 함수 입구.

노드 = 일을 하는 함수, 파이프라인 = 그 함수들을 이어 붙인 작업 순서다.
이 파일에서 네 작업을 찾고, 실제 계산 본문은 아래에 적힌 역할별 파일에서 읽는다.
분석 코드를 한 파일에 모두 쌓지 않아 전체 통계와 모델 학습을 따로 바꾸기 쉽다.

1. analyze_full_data: 전체 데이터 성격 알아보기 (eda_nodes.py)
   받는 것: 전처리가 끝난 문의·답변 표, 이름 변경 설정, 집계 조건.
   하는 것: 전 행을 작은 묶음으로 읽어 업종·의도·중복·길이·라벨 혼동을 센다.
   만드는 것: 전체 통계 JSON, CSV 표, 1~6번 PNG 그림.
   예: 어떤 문의가 많은지, 같은 문장에 서로 다른 의도가 붙었는지 확인한다.
   의도 병합은 T 자료에서 제안만 한다. 원래 이름표를 마음대로 고치지 않는다.

2. tune_comparison_models: 같은 재료로 모델 비교하기 (model_nodes.py)
   받는 것: T 학습 후보, val 검증 후보, 기존 LGB, 탐색할 설정 목록.
   하는 것: 같은 학습 상담으로 LR/RF/XGBoost/CatBoost/LGB를 학습하고, 두/세 모델 결합과 1차→2차 구조도 val에서 고른다.
   특징은 판단 재료다. 네 재료 묶음을 하나씩 빼서 어떤 묶음이 필요한지도 본다.
   만드는 것: 연구용 모델, val 선택 기준, 시험한 설정표, val 성능 곡선.
   마지막 시험지인 test는 이 함수에 주지 않는다. 서비스 모델도 자동 교체하지 않는다.

3. evaluate_comparison_models: 마지막 시험 보기 (model_nodes.py)
   받는 것: 선택이 끝난 연구 모델·통과선, test 후보.
   하는 것: test를 보고 공부하지 않고 이미 정한 판단의 성능만 잰다.
   만드는 것: 모델별 성능·판단 시간·2차 호출 비율·저장 크기 비교표, 특징 제거 비교표, 어떤 재료를 많이 썼는지 나타내는 중요도표.
   적중률 = 전체 문의 중 채택한 비율. 정밀도 = 채택한 문의 중 의도 이름표가 맞은 비율.

4. create_research_report: 팀이 읽을 결과 만들기 (report_nodes.py)
   받는 것: 위의 EDA·비교표와 기존 서비스 LGB의 실제 시험 결과.
   만드는 것: 결과정리.md, 그림, 사람 검토 CSV, 비용 계산 시나리오.
   사람의 답변 O/X 판단은 비워 둔다. 의도가 같다고 실제 답변도 맞는 것은 아니다.
   답변의 {가격}/{날짜}는 사장님이 확인하고 채워야 한다.
"""
from .eda_nodes import analyze_full_data
from .model_nodes import tune_comparison_models, evaluate_comparison_models
from .report_nodes import create_research_report

__all__ = ["analyze_full_data", "tune_comparison_models", "evaluate_comparison_models", "create_research_report"]
