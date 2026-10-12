# 코드 지도

**설정은 `conf/`, 작업 연결은 `pipelines/`, 모델 계산은 `modeling/`, 실행기는 `jobs/`, 웹은 `web/`, 운영 연결은 `mlops/`.**

## Kedro 작업 단계

각 폴더의 `nodes.py`는 실제 작업 함수, `pipeline.py`는 함수의 입력·출력과 실행 순서입니다.

| 폴더 | 하는 일 |
| --- | --- |
| `pipelines/data_processing/` | 원천 CSV/ZIP 읽기 → 문의·답변 정리 → 의도 통합 |
| `pipelines/cache_building/` | 자료 선택 → 문장 임베딩 → 답변 캐시·유사 후보 만들기 |
| `pipelines/verifier_training/` | 답변을 재사용해도 되는지 판단할 모델 학습 |
| `pipelines/evaluation/` | 검증 자료로 통과선 선택 → 테스트 자료로 성능 측정 |
| `pipelines/analysis_reporting/` | EDA·모델 비교·앙상블·캐스케이드 분석·보고서 |
| `pipelines/parameter_sweep/` | 숫자 한 항목을 점차 바꿔 모든 지점의 val 성능·학습 시간 비교 |
| `preprocessing/` | CSV 컬럼 규칙·전처리 방법 선택과 추가 |

## 웹

| 파일 | 하는 일 |
| --- | --- |
| `web/editor.py` | 컬럼 편집·미리보기·전처리 실행 |
| `web/eda.py` | 표본 통계·분포·분석 결과 API |
| `web/workbench.py` | 자료 업로드·실험 예약·상태·비교 |
| `web/routes/` | 편집기·작업실·EDA의 HTTP 주소 등록 |
| `web/assets.py` | 공개 파일 이름과 화면별 파일 위치 연결 |
| `resources/` | editor/·workbench/·eda/·viz/에 화면 파일, 루트에 기본 규칙 |

## MLOps

| 파일 | 하는 일 |
| --- | --- |
| `mlops/tracking.py` | Kedro 실행을 MLflow 실험으로 기록 |
| `mlops/registry.py` | 모델 등록·승인 기준·운영 버전 선택·복구 |
| `mlops/model_bundle.py` | 캐시·벡터·모델·통과선을 묶어 예측 |
| `mlops/handoff.py` | 백엔드 전달 파일 생성·해시·규격·샘플 검사 |
| `mlops/deployment.py` | 공유 잠금 아래 교체·승격·재확인·실패 복구 |
| `mlops/backend_link.py` | 확인된 백엔드의 교체 API 호출·준비 상태 확인 |
| `mlops/monitoring.py` | 추론 통계·운영 상태 기록 |

## 루트 파일

| 파일 | 하는 일 |
| --- | --- |
| `__main__.py`, `ops.py` | 파이프라인·운영 명령의 시작점 |
| `viz.py`, `serving.py` | 흐름도 웹 서버·추천 API 시작점 |
| `jobs/training.py`, `jobs/preprocessing.py` | 예약된 학습·전처리를 별도 작업으로 실행 |
| `jobs/storage.py`, `jobs/states.py` | 안전한 파일 저장·ID 검사·대기/중지/복구 상태 공통 정의 |
| `settings.py`, `pipeline_registry.py`, `bootstrap.py` | 설정·파이프라인 등록·새 설치 준비 |
| `datasets.py` | Kedro의 파일 읽기·쓰기 방식 |
| `embedding.py`, `features.py` | `semcache_core`의 공유 계산 코드로 연결 |
| `modeling/composites.py` | 두 모델 이상을 묶는 앙상블·캐스케이드 |
| `modeling/settings.py`, `modeling/selection.py` | 모델별 입력 규격·기본값과 후보 구조 선택 |
| `modeling/thresholds.py`, `modeling/sweep.py` | 채택선 계산과 파라미터 변화 입력 검사 |
| `cache_helpers.py`, `template_rules.py` | 캐시 선택·답변 템플릿 규칙 |
| `reporting.py`, `visualization.py` | 결과 문서·그림 만들기 |

루트의 `editor.py`, `eda.py`, `workbench.py`, `tracking.py`, `registry.py`, `handoff.py`,
`backend_link.py`, `monitoring.py`, `model_bundle.py`는 **옛 경로를 연결하는 작은 호환 파일**입니다.
기능을 수정할 때는 `web/` 또는 `mlops/` 안의 실제 파일을 엽니다.
기존 import·저장 모델 경로와 `python -m ml_pipeline.ops` 같은 실행 명령을 유지하기 위한 연결입니다.

학습과 서비스가 공유하는 판정 패키지의 실제 소스는 `../semcache_core/`다. [사용법](../../docs/reference/core.md).

`model_settings.py`, `model_selection.py`, `composite_models.py`, `threshold_selection.py`, `parameter_sweep.py`는 `modeling/`로 연결한다. `experiment_worker.py`, `editor_job.py`는 기존 `python -m` 명령을 `jobs/`에 연결한다. 이 파일에는 계산 코드를 추가하지 않는다.
