# 노드 함수 읽는 법

노드는 한 가지 작업을 하는 상자입니다. 상자 안에서 실제 일을 하는 코드는 **함수**이고,
여러 상자 사이에 자료가 오가는 순서를 정한 것은 **파이프라인**입니다.

```text
원천 대화
  → 문의와 답변 짝짓기 → 의도·컬럼 정리
  → 용도별 자료 선택 → 문장을 숫자로 변환 → 비슷한 문의 묶기 → 대표 문의·답변 저장
  → 재사용 후보 비교 → LightGBM 학습 → 모델 점수 계산
  → 검증으로 통과선 선택 → 테스트로 최종 성능 확인
```

## 어느 파일부터 읽을까?

각 함수 아래의 `""" ... """`에는 **입력 → 처리 → 출력 → 예시**를 적었습니다.
복잡한 부분 옆의 `#` 주석은 그 계산이 필요한 이유를 설명합니다.

| 순서 | 실행 함수 | 쉽게 말하면 | 소스 파일 |
| --- | --- | --- | --- |
| 01 | `load_shop_csvs` | 원천 파일과 필요한 컬럼이 있는지 확인 | [전처리 nodes.py](../../src/ml_pipeline/pipelines/data_processing/nodes.py) |
| 02 | `stream_shop_qa_with_audit` | QA번호별 연속 Q/A를 짝짓고 제외·복구·중복 건수를 기록 | 전처리 nodes.py |
| 03 | `clean_intent_batches` | 문의 종류 이름표와 결과 컬럼을 정리 | 전처리 nodes.py |
| 04 | `select_model_data` | 캐시·학습·검증·테스트 자료를 용도별로 고름 | [캐시 nodes.py](../../src/ml_pipeline/pipelines/cache_building/nodes.py) |
| 05 | `embed_cache_inputs` | 문의와 답변 틀을 의미 비교용 숫자로 바꿈 | 캐시 nodes.py |
| 06 | `cluster_cache` | 비슷한 문의끼리 묶고 묶는 설정을 비교 | 캐시 nodes.py |
| 07 | `build_semantic_cache` | 각 묶음의 대표 문의와 기존 답변을 고름 | 캐시 nodes.py |
| 08 | `correct_cache_templates` | 대표 답변 문구를 다듬고 변경 내역을 남김 | 캐시 nodes.py |
| 09 | `prepare_verifier_candidates` | 문의마다 가까운 캐시와 판단 재료 11개를 붙임 | [학습 nodes.py](../../src/ml_pipeline/pipelines/verifier_training/nodes.py) |
| 10 | `train_cache_verifier` | 의도가 맞는 후보를 구별하는 모델을 학습 | 학습 nodes.py |
| 11 | `score_cache_candidates` | 검증·테스트 문의의 후보에 모델 점수를 붙임 | 학습 nodes.py |
| 12 | `select_cache_threshold` | 검증 자료에서 채택 통과선을 선택 | [평가 nodes.py](../../src/ml_pipeline/pipelines/evaluation/nodes.py) |
| 13 | `evaluate_cache_verifier` | 테스트 자료에 통과선을 적용해 최종 성능을 보고 | 평가 nodes.py |

전처리의 전체 실행 함수는 `stream_shop_qa_with_audit`(내부 `stream_shop_qa`와 같은 규칙), `clean_intent_batches`입니다.
웹 미리보기에서 쓰는 `prepare_shop_qa`, `clean_intents`는 작은 표를 바로 처리합니다.
Viz의 노드 식별자에는 `prepare_shop_qa`, `clean_intents`를 사용하므로 실제 호출 함수 이름과 구별하세요.

같은 폴더의 `pipeline.py`는 상자를 잇는 연결도입니다.
`inputs`는 받는 자료 이름, `outputs`는 다음 상자에 넘기는 자료 이름입니다.
`params:...`는 자료가 아니라 YAML에서 읽는 설정입니다.
함수가 내놓은 결과의 저장 위치는 [catalog.yml](../../conf/base/catalog.yml)에서 정합니다.
[pipeline_registry.py](../../src/ml_pipeline/pipeline_registry.py)의 `model_training`은 캐시·학습·평가를 합친 실행 이름입니다.

## 어려운 말은 이렇게 읽으면 됩니다

| 말 | 뜻과 예시 |
| --- | --- |
| 인텐트·라벨 | 문의 종류 이름표. 배송 문의, 환불 요청처럼 문장이 하려는 말을 표시 |
| 배치 | 큰 자료를 나누어 처리하는 묶음. 예를 들어 10,000행씩 읽기 |
| 반복자·yield | 다음 묶음을 요청받을 때마다 조금씩 자료를 내놓는 방법 |
| 정규화 문장 `norm` | 비교·중복 묶음을 위한 정리된 문장. BGE가 읽는 `text`와 별도 |
| 답변 틀 `reply_tmpl` | 바뀔 수 있는 가격·숫자 등을 자리표시자로 바꾼 답변 문구. 방법에 따라 다름 |
| 임베딩·벡터 | 문장 의미를 비교할 수 있도록 만든 숫자 목록 |
| PCA | 숫자 목록의 길이를 줄여 더 작게 표현하는 방법 |
| DBSCAN·군집 | 가까이 모인 문의를 같은 묶음으로 찾는 방법과 그 묶음 |
| 캐시 | 새 문의에 꺼내 쓸 대표 문의·기존 답변 모음 |
| 순도 `purity` | 한 문의 묶음에서 가장 많은 종류의 문의가 차지하는 비율 |
| 특징 `FEATURES` | 모델이 판단에 쓰는 재료. 유사도, 문장 길이, 겹치는 표현 등 |
| 정답 `y` | 문의와 캐시의 의도가 같으면 1, 다르면 0. 입력 특징에는 넣지 않음 |
| 임계값 `threshold` | 점수가 이 값 이상일 때 캐시를 채택하는 통과선 |
| 적중률 | 전체 문의 중 캐시를 채택한 비율 |
| 정밀도 | 채택한 문의 중 문의와 캐시의 의도 이름표가 같은 비율 |

## 예를 들어 전체 과정은 이렇습니다

1. 고객이 '배송비 얼마예요?'라고 묻고 가게가 '3000원입니다.'라고 답한 기록을 연결합니다.
2. BGE로 문의 의미를 숫자로 바꾸고 비슷한 배송 문의와 묶습니다.
3. 그 묶음의 대표 문의와 기존 답변을 캐시에 저장합니다.
4. 다른 문의가 들어오면 가까운 캐시를 찾고, 의도가 맞을지 LightGBM으로 판단합니다.
5. 검증 자료에서 판단 점수의 통과선을 정하고 테스트 자료로 마지막 성능을 봅니다.

**BGE는 이미 학습된 모델로 문장을 변환하고, 여기서 새로 학습하는 판단 모델은 LightGBM입니다.**
의도 일치 정밀도가 높아도 실제 가격이나 배송일이 맞는지는 별도의 답변 평가가 필요합니다.
val에서 기준을 고르고 test는 최종 성능 확인에 사용합니다.
같은 상담이 양쪽에 섞이지 않도록 상담 단위로 나눕니다.

## 어디를 수정해야 할까?

- 전처리 방법·컬럼 이름·새 컬럼: [웹 편집기](../guides/editor.md) 또는 `preprocessing/methods/`와 전처리 설정.
- 표본 수·임베딩 모델·군집 조건·학습 설정: [parameters_model.yml](../../conf/base/parameters_model.yml).
- 노드 안의 계산 방식: 해당 `nodes.py` 또는 그 함수가 부르는 보조 모듈.
- 새로운 자료를 넘기거나 새 노드를 붙이는 연결: 해당 `pipeline.py`와 필요하면 `catalog.yml`.
- 데이터의 분포·결측·길이와 평가 결과 확인: [EDA 화면](../guides/eda.md).

## 05 EDA와 비교 실험

| 노드 | 쉬운 설명 | 실제 함수 파일 |
|---|---|---|
| 전체 데이터 EDA | 모든 문의를 세어 분포·중복·의도 혼동을 그림으로 본다 | `analysis_reporting/eda_nodes.py` |
| 모델 비교·특징 제거 학습 | 같은 시험 재료로 세 모델을 공부시키고 재료를 하나씩 빼 본다 | `analysis_reporting/model_nodes.py` |
| 비교 모델 최종 시험 | val에서 정한 기준으로 test를 한 번 평가한다 | `analysis_reporting/model_nodes.py` |
| 그림·결과 보고서 | 숫자를 문서로 정리하고 사람이 확인할 빈 O/X 표를 만든다 | `analysis_reporting/report_nodes.py` |

모든 함수 입구는 `analysis_reporting/nodes.py`, 연결도는 `analysis_reporting/pipeline.py`에서 찾는다.

## 웹 작업실에서 실행하는 역할

- `workbench.py`: 자료와 설정을 확인하고 실험마다 독립된 설정·출력 폴더를 만든다. 직접 모델을 학습하지 않는다.
- `jobs/training.py`: 예약을 한 번만 가져와 실제 Kedro 실행을 시작하고 성공·실패·중지를 기록한다.
- `fast_training`: 기존 후보 특징으로 판단 모델 학습 → val/test 점수 계산 → validation 기준 선택 → test 평가를 실행하는 네 노드의 묶음이다. 임베딩·캐시 생성 노드는 실행하지 않는다.
- `tracking.py`: 같은 실험의 이름·설정·성능·구성품을 MLflow 실행과 연결한다.
- `registry.py`: 완성된 모델을 candidate 버전으로 보관한다. 가상 연습 데이터 모델은 운영 승인을 통과하지 못한다.

각 실험의 결과는 `data/web_experiments/<실험ID>/`에 저장된다. 기존 모델 설정을 바꿀 때도 비교 전 기준 결과가 남는다.

## 여러 모델 구조 비교

`architecture_comparison`은 기존 후보를 재사용하여 기본 모델 재학습·평가와 여러 모델 비교 두 노드를 연결한다.
`modeling/composites.py`의 SoftVotingClassifier는 두/세 모델의 확률을 가중 평균한다.
CascadeClassifier는 1차 점수가 애매한 행만 2차 모델에 보내므로 호출량이 실제로 달라진다.
`model_nodes.py`는 동일한 학습 상담으로 부품을 학습하고, val에서 결합 비율·경계를 고른 뒤 test에 고정 적용한다.

## 파라미터 변화 비교

`pipelines/parameter_sweep/nodes.py`의 `run_parameter_sweep`는 같은 시험 재료(T/val)를 놓고 숫자 하나만 바꿔 모든 값의 모델을 새로 학습합니다. `create_sweep_report`는 그 실제 성능을 CSV·JSON·PNG로 저장합니다. test 자료와 서비스 모델은 이 단계에 입력되지 않습니다. [조건과 사용법](../models/parameter-sweep.md).
