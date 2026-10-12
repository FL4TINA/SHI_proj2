# MLData 기반 모델 파이프라인

최신 QA번호 전처리 결과를 사용합니다. 완성 Parquet도 작업실에서 바로 선택할 수 있습니다. [2026-10-08 변경 안내](../history/preprocessing-20261008.md).

```text
전처리 → 학습 표본 준비 → bge-m3 → PCA → DBSCAN → 답장 캐시
                                                   ↓
                    후보 검색 → 특징 11개 → LightGBM → val 기준값 → test 평가
```

## 실행

```bash
# 전처리 결과가 있는 경우 GPU로 모델 단계 실행
docker compose run --rm --build ml-pipeline kedro run --pipelines model_training --params embedding.device=cuda
# 원천 자료부터 전체 실행
docker compose run --rm --build ml-pipeline
```

GPU가 없으면 서비스 이름을 `ml-pipeline-cpu`로 바꾸고 `embedding.device=cpu`를 사용합니다.
첫 실행에서는 BGE 모델을 다운로드합니다. 표본 수는 `conf/base/parameters_model.yml`에서 정합니다.
단계별 파이프라인은 `cache_building`, `verifier_training`, `evaluation`입니다.
[배포 안내](../operations/deployment.md)를 참고하세요.

## 입력과 분할

- 원천 학습 `T`, 검증 `V`를 유지합니다.
- `T`에서 `qa_id` MD5 오름차순으로 캐시 구성 200,000건을 표본 추출합니다.
- 캐시 구성에 사용한 문장과 상담을 제외한 `T`에서 판정 학습 200,000건을 추출합니다.
- `V`는 MLData와 같은 `md5(consult_id) % 2`로 val/test로 나눕니다.
- 조기 종료는 판정 학습 내부에서 상담 해시 `% 10`으로 분리한 10%를 사용합니다. val은 추천 기준값 선택, test는 최종 보고에만 사용합니다.
- 정답은 `intent_clean`과 캐시 군집의 최다 인텐트가 같은지입니다. 원본 라벨은 `intent_raw`에 보존하며 정답 인텐트를 문의 특징으로 넣지 않습니다.

## 구성

| 파이프라인 | 내용 |
|---|---|
| `cache_building` | 표본 준비, bge-m3 문의·답장 임베딩, PCA 50차원, DBSCAN 탐색, 대표 문의와 답장 2개, 답장 교정 |
| `verifier_training` | 공통 유사도 필터 없음(null), 공유 패키지의 특징 11개, LightGBM 학습·예측 |
| `evaluation` | val에서 precision 0.95 이상 중 적중률 최대 기준값 선택, test 및 업종별 평가 |
| `model_training` | 위 3개를 순서대로 연결 |

LightGBM 설정은 MLData의 기존 서비스 모델을 사용합니다: 트리 최대 2,000개, learning_rate 0.05, num_leaves 63, min_child_samples 50, subsample·colsample_bytree 0.8.
이전 기준값 0.76을 고정하지 않고 새 val 결과로 다시 선택합니다. 목표를 만족하는 기준값이 없으면 `threshold: null`을 저장하고 해당 방식의 추천을 모두 거절합니다.

## 메모리 처리

- 전체 Parquet를 메모리에 읽지 않고 배치로 읽어 표본만 유지합니다.
- 임베딩은 중복 문장을 한 번만 처리하고, 모델 설정과 문장 순서를 포함한 SHA-256 키로 디스크에 저장합니다.
- 임베딩 배열은 메모리 맵으로 읽습니다. 임베딩 모델은 단계가 끝나면 해제합니다.
- 가중치 DBSCAN은 MLData와 같이 같은 `norm`을 묶고 빈도를 가중치로 사용합니다. 반경 조회를 순차적으로 수행해 전체 이웃 그래프를 메모리에 보관하지 않습니다.
- PCA 결과는 군집화에만 사용합니다. 실제 후보 검색은 원래 bge-m3 공간에서 코사인 유사도로 수행합니다.

MLData 대비 추가로 같은 상담을 캐시 구성·판정 학습에 중복 사용하지 않습니다. 조기 종료도 `model_compare.py`의 방식대로 학습 내부에서 합니다. 따라서 과거 수치와 정확히 같은 성능을 보장하지 않습니다.

## 생성 파일

```text
data/05_model_input/
  build_data.parquet          캐시 구성 표본
  verifier_train.parquet      판정 학습 표본
  val_data.parquet            기준값 선택용
  test_data.parquet           최종 평가용
  *_candidates.parquet        문의·캐시 쌍의 특징과 정답

data/06_models/
  cache_intent_clean.parquet  대표 문의·추천 답장
  cache_emb_intent_clean.npy  대표 문의 임베딩
  pca.joblib                  학습한 PCA
  dbscan_parameters.json     선택한 군집화 설정
  verifier_lgbm.pkl           LightGBM 판정 모델
  verifier_metadata.json     특징 순서·학습 정보
  thresholds.json            val에서 선택한 기준값

data/08_reporting/
  samples.json                표본·분할 건수
  dbscan_grid.csv              군집화 탐색 결과
  template_changes.csv         답장 교정 내역
  val_scored.parquet           val 문의별 판정 결과
  test_scored.parquet          test 문의별 판정 결과
  val_curves.csv               기준값별 val 성능
  test_metrics.json            최종 성능
  test_comparison.csv          유사도·순도·LightGBM 비교
  test_category_rates.csv      업종별 결과
```

평가 precision은 라벨 일치 기준입니다. 사람이 판단한 답장 적절성과 같은 지표가 아닙니다.
일상 대화 데이터 `data/01_raw/daily/`는 이 소상공인 모델 파이프라인에 포함하지 않습니다.

