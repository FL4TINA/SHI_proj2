# 보고서 기반 전체 파이프라인

`MLData/reports/결과정리.md`의 방법을 Kedro에 연결했습니다. 원래 MLData 코드를 실행하거나 기존 결과 숫자를 복사하지 않습니다.

```text
원천 ZIP/CSV → 문의·답변 연결 → 의도/컬럼 정리
                              ├→ 전체 EDA → 분포·중복·라벨 잡음 그림
                              └→ BGE → PCA/DBSCAN → 답변 캐시
                                 → 후보/특징 11개 → 서비스 LightGBM
                                 → val 통과선 → test 서비스 평가
                                 → LR/RF/XGBoost/CatBoost/LGB 튜닝(val) → 특징 제거(val)
                                 → test 모델 비교 → 중요도·검토표·결과정리.md
```

## 실행

Windows PowerShell에서 한 줄씩 실행합니다.

```powershell
cd D:\SHI_PJT2\ml-pipeline
# 코드 변경을 학습 이미지에 반영한다.
docker compose build ml-pipeline
# 기존 전처리·후보·서비스 학습 결과가 있는 경우: BGE를 다시 실행하지 않는다.
docker compose run --rm ml-pipeline kedro run --pipelines research
# 새 자료로 전처리부터 보고서까지 전부 실행할 경우.
docker compose run --rm ml-pipeline
# 웹 그림·비교표를 확인한다.
docker compose up -d --build editor
```

화면: http://localhost:8081/editor/eda 의 **전체 EDA · 모델 비교 실험** 영역.

| 이름 | 실행 범위 | 필요한 기존 결과 |
|---|---|---|
| `eda` | 전체 통계와 1~6번 그림 | `shop_qa_clean` |
| `model_comparison` | 비교 모델 튜닝·특징 제거·최종 평가 | train/val/test 후보, 서비스 LGB |
| `reporting` | 그림·검토표·최종 문서 | EDA 요약, 비교표, 서비스 test 결과 |
| `research` | 위 3개를 합친 분석 전체 | 전처리, 캐시 구성 표본, 후보, 서비스 평가 |
| `model_training` | 기존 임베딩·캐시·서비스 LGB·평가 | 전처리 결과 |
| `full`, 기본 실행 | 원천 전처리부터 연구 보고서까지 | 원천 ZIP/CSV |

CPU 환경은 명령의 `ml-pipeline`을 `ml-pipeline-cpu`로 바꿉니다. 새 데이터는 전체 실행합니다. 후보만 옛 자료인 상태에서 EDA 결과만 새 자료로 갱신하면 서로 다른 실행 결과가 섞일 수 있습니다.

## 파일

| 위치 | 내용 |
|---|---|
| `data/08_reporting/eda_summary.json` | 전체 문의 수·의도 분포·중복 비율 등 |
| `data/08_reporting/eda/` | 1~6번 PNG/CSV, 변수 설명, T 라벨 혼동/병합 제안 |
| `data/06_models/research/` | 연구 모델과 val 선택 기준/설정 |
| `data/08_reporting/research/` | 모델 비교, val 튜닝표/곡선, 특징 제거, 중요도 CSV |
| `data/08_reporting/research/report/` | `결과정리.md`, 모델/중요도/7~8번 그림, 기준 비교, 검토 CSV, 비용 시나리오 |

`research`는 서비스용 `verifier_lgbm.pkl`과 `thresholds.json`을 자동 교체하지 않습니다. 전체 실행은 같은 경로의 이전 산출물을 교체하므로 전처리 방법을 비교할 때는 설정과 결과 폴더를 먼저 보관합니다.

## 판단 기준

- 원천 T/V를 유지합니다. V는 상담 해시로 val/test로 나눕니다.
- LR: C 4개, RF: 최소 잎 표본×특징 선택 6조합, LGB: 16개 무작위 조합.
- 같은 11개 특징·같은 후보 조건입니다. 의도는 정답이고 입력 특징이 아닙니다.
- LGB 조기 종료는 T의 상담 해시 10%만 사용합니다.
- **val**에서 목표 의도 일치율 95% 이상 중 적중률이 가장 큰 통과선을 고릅니다. 못 찾으면 채택하지 않습니다.
- 튜닝 함수는 test를 입력으로 받지 않습니다. test는 선택된 모델의 마지막 보고에만 사용합니다.
- 특징 제거: 유사도 2개 / 군집 4개 / 문장 길이 2개 / 단어 비교 3개.
- 적중률 분모는 전체 test 문의, AP/AUC는 후보 문의입니다. 표준화 LR 계수와 LGB gain 중요도를 따로 기록합니다.
- 병합 제안은 T에서만 계산합니다. 제안표를 사람이 검토한 다음 원천 `intent_merge_20261008.json`을 수정하고 전체 실행합니다.

전체 EDA는 원천 전체를 RAM에 펼치지 않습니다. 작은 배치를 읽고 DuckDB에 집계용 이름·길이·참거짓만 담습니다. 메모리 제한은 집계 엔진의 제한이며 프로세스 전체 RAM의 상한을 보장하지는 않습니다.

## 사람이 해야 할 검토

`review_random_accepted.csv`의 `judgment`에 O/X, `reviewer`에 실제 검토자, `comment`에 이유를 적습니다. 자동 라벨 `y`와 사람의 답변 판단은 다른 값입니다. 표에는 고객 문의·추천 답변이 있으므로 실제 데이터처럼 보관합니다.

`review_diagnostics.csv`는 의도 정답/오답에서 각각 추출한 진단용입니다. 이 표의 O/X 비율로 전체 사람 정확도를 추정하지 않습니다. 기존 Claude 1인의 과거 수치도 새 사람 검토 결과로 쓰지 않습니다.

답변은 **추천 → 사장님 확인** 용도입니다. `{가격}`·`{날짜}`·`{숫자}`를 실제 값으로 채우며 자동 발송 기능은 없습니다. 업종별 평가를 보고 적용 범위를 별도 결정합니다.

## 설정 교체

노드 코드를 고치지 않고 `conf/base/parameters_analysis.yml` 또는 `conf/local/`에서 EDA 조건·탐색 공간·검토 표본 수·비용 가정을 바꿉니다.

비용 단가는 입력/출력 토큰 **100만 개당** 단위입니다. 네 토큰/단가 값이 모두 설정된 경우에만 금액을 계산합니다. 임베딩·운영비를 빼기 전 총액이고 모든 채택이 LLM 호출 1회를 대체한다는 시나리오입니다.

기존 보고서의 원래 라벨 캐시 7% → 정리 라벨 16.1% 비교는 별도 재학습 실험이므로 이번 결과에 사실처럼 복사하지 않습니다. 유사도 0.65와 정확 문장 조회는 현재 캐시/캐시 구성 표본에서 다시 계산한 참고 기준입니다.
