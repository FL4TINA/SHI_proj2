# ML 파이프라인 아키텍처

현재 코드 기준 (2026-10-12 검토): **ML Pipeline 0.9.9 · Python 3.13 · semcache_core 0.3.3**.

**원천 대화에서 재사용할 답변 후보를 만들고, 새 문의에 그 답변을 써도 되는지 판단하는 모델을 학습한다.**
여러 모델의 성능을 비교하고 검증한 뒤, 백엔드가 읽을 수 있는 버전별 폴더로 전달한다.

이 문서는 `ml-pipeline/`의 구조다. 제품 전체의 FastAPI·React·PostgreSQL 구조와 연결하는 기준은
[제품 아키텍처 검토](docs/history/architecture-review.md)에 있다.


작업실은 **왼쪽 5단계 사이드바 + 오른쪽 단일 작업 영역**이다. 자료 → 전처리·저장 → 모델 선택(BGE/ML 구분) → 학습 → 결과 비교 순서로 사용한다. 이동은 폼과 실행 예약을 유지하며, 상태 갱신·학습 완료는 화면을 강제로 이동시키지 않는다. URL의 단계는 새로고침 후 복원하지만 미저장 입력값의 복원과는 별개다.

문서 지도는 [설명서 목록](docs/README.md), 파일별 수정 위치는 [코드 구조](docs/reference/code-layout.md), 설치 환경과 앱 이미지 구분은 [Docker 이미지](docs/operations/docker-images.md)를 따른다. 데이터·모델·실험은 `data/`, 개인 설정은 `conf/local/`과 `.env`에 남고 소스 ZIP에 포함되지 않는다.

## 1. 전체 흐름

색깔 상자 하나가 작업 영역 하나다. 화살표는 다음 작업이 받아야 하는 결과다.

```mermaid
flowchart TB
    subgraph PRE["① 자료 준비 · 전처리"]
        RAW["원천 ZIP / CSV"] --> CLEAN["QA번호 짝짓기 / 중복 제거 / 의도·컬럼 정리"]
        QA["완성 QA Parquet 업로드"] --> AUDIT["컬럼·자료형·모든 행 검수"] --> SPLIT
        CLEAN --> SPLIT["캐시 구성 / 학습 / 검증 / 테스트 자료"]
    end
    subgraph CACHE["② 임베딩 · 답변 캐시"]
        EMB["BGE-M3 문장 → 벡터"] --> CLUSTER["PCA + DBSCAN 군집"]
        CLUSTER --> TEMPLATES["대표 문의·답변 + 검색 벡터"]
    end
    subgraph MODEL["③ 판단 모델 · 평가"]
        FEATURES["문의별 캐시 후보 + 11개 특징"] --> TRAIN["LightGBM 학습"]
        TRAIN --> VAL["검증 자료로 채택 기준 선택"]
        VAL --> TEST["테스트 평가 / 백엔드 시뮬레이션"]
    end
    subgraph RESEARCH["④ EDA · 여러 모델 비교"]
        EDA["자료 분포·누락·통계"]
        COMPARE["LR / RF / XGB / CatBoost / LightGBM<br/>앙상블 / 캐스케이드"]
        REPORT["비교 CSV / 그림 / Markdown 보고서"]
        EDA --> REPORT
        COMPARE --> REPORT
    end
    subgraph DELIVERY["⑤ 기록 · 검증 · 백엔드 전달"]
        TRACK["MLflow: 조건·지표·파일·버전 기록"]
        EXPORT["전달 파일 생성 / 공식 10건·품질 검증"]
        BACKEND["백엔드 semcache_core 로드 / 모델 교체"]
        EXPORT --> BACKEND
    end
    SPLIT --> EMB
    SPLIT --> FEATURES
    TEMPLATES --> FEATURES
    CLEAN --> EDA
    FEATURES --> COMPARE
    TRAIN --> COMPARE
    TEST --> REPORT
    TRAIN -. "실행 기록" .-> TRACK
    REPORT -. "결과 기록" .-> TRACK
    TEST --> EXPORT
    TEMPLATES --> EXPORT
    style PRE fill:#e3f2fd,stroke:#1565c0,color:#102030
    style CACHE fill:#e8f5e9,stroke:#2e7d32,color:#102030
    style MODEL fill:#fff3e0,stroke:#ef6c00,color:#102030
    style RESEARCH fill:#f3e5f5,stroke:#7b1fa2,color:#102030
    style DELIVERY fill:#fce4ec,stroke:#c2185b,color:#102030
```

**학습 완료와 운영 모델 교체는 별도 작업이다.** 비교에서 1등한 모델을 자동으로 백엔드에 덮어쓰지 않는다.
그림은 의존 관계를 설명한다. 실제 Kedro 실행 순서는 필요한 입력이 준비되는 순서로 정해진다.

## 2. 각 도구의 역할

| 도구 / 파일 | 쉽게 말하면 | 맡는 일 |
| --- | --- | --- |
| `nodes.py` | 작업자 | 자료를 받아 전처리·학습·평가 등의 함수 실행 |
| `pipeline.py` | 작업 순서표 | 어떤 함수에 어떤 입력·출력을 연결할지 정의 |
| `catalog.yml` | 저장 주소록 | 결과 이름을 실제 파일 경로와 읽기·쓰기 방식에 연결 |
| `parameters_*.yml` | 조절 손잡이 | 컬럼 규칙, 표본 수, 모델별 학습 조건, 평가 목표 설정 |
| Kedro | 작업 진행자 | 위 연결도를 따라 입력 로드 → 함수 실행 → 결과 저장 |
| Kedro Viz | 흐름 지도 | 노드·데이터·역할 표시. 계산은 Kedro가 수행 |
| 작업실 / 편집기 | 조작 화면 | 설정 편집, EDA 확인, 학습 요청, 실험 결과 비교 |
| MLflow | 실험 기록장 | 실행 조건·지표·보고서·모델 버전 기록 |
| Docker | 실행 환경 상자 | 다른 PC에서도 같은 Python·패키지 환경으로 실행 |
| `semcache_core` | 백엔드용 판정기 | 전달받은 모델로 실제 문의의 캐시 재사용 여부 판단 |

## 3. 데이터가 모델이 되는 과정

| 단계 | 하는 일 | 주요 결과 |
| --- | --- | --- |
| 원천 읽기 | ZIP 안 CSV 또는 폴더의 CSV 경로 확인 | 파일 목록. 원천 전체를 한꺼번에 메모리에 올리지 않음 |
| 전처리 | QA번호별 연속 Q/A 묶기, 화자·순번 검사, T 우선 완전 중복 제거, 문구·의도·컬럼 정리 | `data/03_primary/shop_qa_clean.parquet` |
| 자료 선택 | 캐시 구성용·판단 모델 학습용·검증용·시험용 자료 구분 | `data/05_model_input/`, `data/08_reporting/samples.json` |
| 임베딩 | BGE-M3로 문의·답변을 숫자 벡터로 변환 | `data/04_feature/` |
| 캐시 구성 | PCA·DBSCAN으로 문의 묶기, 대표 문의·답변 선정, 교정표 적용 | `data/06_models/cache_intent_clean.parquet`, `cache_emb_intent_clean.npy` |
| 특징 생성 | 새 문의와 검색된 캐시 후보를 비교하는 11개 숫자 만들기 | `data/05_model_input/{train,val,test}_candidates.parquet` |
| 판단 모델 학습 | 특징으로 캐시 후보와 문의의 의도가 맞는지 학습 | `data/06_models/verifier_lgbm.pkl`, `verifier_metadata.json` |
| 기준 선택 | 검증 자료에서 목표 정밀도를 만족하며 최대한 많이 채택하는 기준 찾기 | `data/06_models/thresholds.json` |
| 테스트 평가 | 선택이 끝난 모델·기준을 시험 자료에 적용 | `data/08_reporting/test_metrics.json` 등 |
| EDA·모델 비교 | 자료 통계, 여러 모델, 특징 제거 효과, 중요도 비교 | `data/08_reporting/eda/`, `research/` |
| 전달 | 모델·캐시·기준·검증 자료를 같은 버전으로 묶기 | `data/10_delivery/<버전>/` |

완성 QA Parquet는 재짝짓기 없이 모델 입력으로 연결한다. [2026-10-08 상세 규격](docs/history/preprocessing-20261008.md).
웹 업로드도 원천 CSV/ZIP과 완성 QA Parquet를 구분한다. 완성 QA는 전체 행 검수 후 자료함에 보관하고 `model_training`·`research`로 연결한다. [업로드와 검수 구조](docs/guides/prepared-data.md).

전처리는 작은 묶음과 DuckDB의 디스크 정렬을 사용한다. `ParquetBatchDataset`은 Parquet 결과를 묶음 단위로 다룬다.
전처리 방법은 `mldata`, `minimal`, `custom` 중 설정으로 선택하며, 추가 방법은 `preprocessing/methods/`에 넣는다.

**임베딩 모델 자체를 새로 학습하는 구조는 아니다.** 고정된 BGE-M3로 벡터를 만들고, 그 결과로 판단 모델을 학습한다.
PCA 벡터는 군집 구성에 사용하고, 실제 최근접 캐시 검색은 원래 BGE 벡터를 사용한다.

### 자료 구분과 공정한 비교

- 원천의 Training(T) / Validation(V) 구분을 유지한다. V는 상담 ID 기준으로 검증(val)·시험(test)으로 나눈다.
- 캐시·판단 학습 표본은 `qa_id` MD5 오름차순으로 뽑는다. 기본 설정에서 캐시 구성에 쓴 상담은 판단 모델 학습 상담에서 제외한다.
- 판단 모델 학습 T 안에서도 상담 기준으로 학습 90%·조기 종료 확인 10%를 나눈다.
- 하이퍼파라미터, 앙상블·캐스케이드 설정, 최종 채택 기준은 검증 자료로 선택한다.
- 시험 자료는 선택이 끝난 뒤 최종 성능 확인에 사용한다.

비교 모델은 **로지스틱 회귀, 랜덤 포레스트, XGBoost, CatBoost, 기본·튜닝 LightGBM**이다.
로지스틱 회귀는 스케일링을 포함한다. 모델마다 학습 설정 파일과 전용 학습 방법이 있다.
추가로 **확률 평균·가중 투표 앙상블**과 **2~4단계 캐스케이드**를 비교한다. 후보 모델과 연결 규칙을 화면에서 정하고 그림으로 확인한다. 앙상블 조합 크기는 2~6개다.

웹에서 모델을 여러 개 체크하면 한 실험 안에서 선택한 모델만 차례로 학습·비교한다.
기본 LightGBM은 서비스 평가 기준으로 항상 포함하고, 결합 구조의 부품 모델은 자동으로 포함한다.
단일 모델 목록은 `comparison.selected_models`, 결합 후보군·조합 크기·단계 순서는 `comparison.composite_search`에 저장한다. 후보군 설정이 없으면 옛 고정 조합도 실행할 수 있다.
앙상블의 가중치는 균등·직접 입력·val 탐색 중 하나다. 캐스케이드는 중간 점수만/상한 이하/하한 이상 넘김을 고르고, 단계별 경계를 직접 정하거나 val로 탐색한다. 예: RF → 0.2~0.8인 문의만 → XGBoost. 높은 단계 점수도 최종 채택 기준을 따로 적용한다.
[계산식과 구간 선택](docs/models/model-comparison.md)을 참고한다.

현재 백엔드 전달기는 **LightGBM 판정 모델**을 기준으로 한다.
다른 구조를 운영에 쓰려면 해당 모델의 내보내기·로딩·공식 검증 규격까지 맞춰야 한다.

### 성능 숫자의 뜻

| 숫자 | 뜻 |
| --- | --- |
| 채택률 / `hit_rate` | 전체 문의 중 캐시 답변을 쓰기로 한 비율 |
| 정밀도 / `precision` | 채택한 문의 중 캐시 후보와 의도가 맞는 비율 |
| AP / ROC-AUC | 점수로 맞는 후보와 틀린 후보를 구별하는 성능 |
| 학습 시간 | 모델을 만드는 시간. 서비스 응답 시간은 별도 측정 |

정밀도는 **의도 라벨 일치 기준**이다. 답변 문장 속 모든 사실이 맞다는 보장은 아니므로 실제 답변 검토도 필요하다.
운영 기준은 검증 점수의 실제 경계에서 고르며, 소수점 두 자리로 반올림하지 않는다.
보고서의 `0.8175606002894978`, 캐시 `658개` 같은 값은 특정 모델의 결과다. 새 학습 결과에 고정하지 않는다.

백엔드 시뮬레이션 파일은 `data/08_reporting/backend/validation_threshold_curve_all.csv`다.
열은 `threshold`, `hit_rate`, `accuracy`, `correct_per_100`, `wrong_per_100`, `llm_per_100`이다.
여기서 `accuracy`는 채택 건의 의도 일치율이고, `llm_per_100`은 미채택 건을 LLM으로 보낸다고 가정한 값이다.
실제 LLM 호출·비용 기록은 아니다. 표시용 곡선에도 실제 선택된 기준값을 포함한다.

## 4. 어떤 파이프라인을 실행하나?

등록 위치: [pipeline_registry.py](src/ml_pipeline/pipeline_registry.py).

| 실행 이름 | 실행 범위 | 필요한 기존 결과 |
| --- | --- | --- |
| `data_processing` | 원천 → 전처리 완료 표 | 원천 ZIP/CSV와 전처리 설정 |
| `cache_building` | 자료 선택 → 임베딩 → 캐시 구성 | 전처리 완료 표 |
| `verifier_training` | 후보 특징 생성 → 판단 모델 학습 → 점수 계산 | 캐시·벡터·모델 입력 표 |
| `evaluation` | 기준 선택 → 시험 평가 → 백엔드 시뮬레이션 | 학습 모델 정보·검증/시험 점수 |
| `model_training` | 캐시 구성 + 판단 모델 학습 + 평가 | 전처리 완료 표 |
| `fast_training` | 기존 후보 특징으로 판단 모델 학습·평가 | 이전 후보 특징·캐시·관련 메타데이터 |
| `eda` | 전처리 완료 자료 통계·그림 | 전처리 완료 표 |
| `model_comparison` | 여러 모델 선택·학습 → 시험 성능 비교 | 학습/검증/시험 후보 특징·기본 판단 모델 |
| `architecture_comparison` | 빠른 학습 + 여러 모델 비교 | 기존 후보 특징·캐시·관련 메타데이터 |
| `reporting` | 결과들을 Markdown·그림으로 정리 | EDA·모델 비교·시험 평가 결과 |
| `research` | EDA + 모델 비교 + 보고서 | 전처리·후보 특징·모델·평가 결과 |
| `full` / 기본 실행 | 전처리부터 학습·비교·보고서까지 | 원천 자료와 설정 |

`model_training` 같은 이름은 노드 묶음의 별명이며 별도 폴더를 뜻하지 않는다.
전처리·표본·임베딩·캐시 구성을 바꿨으면 후보 특징을 다시 만들어야 한다. 그때 `fast_training`만 실행하면 안 된다.

PowerShell에서 `ml-pipeline/` 폴더를 기준으로 실행한다.

```powershell
# 전체: 오래 걸리는 전처리·임베딩까지 포함
docker compose run --rm ml-pipeline kedro run --pipelines full

# 후보 특징이 이미 있을 때: 여러 모델과 조합을 다시 비교
docker compose run --rm ml-pipeline kedro run --pipelines architecture_comparison
```

CPU 실행은 서비스 이름을 `ml-pipeline-cpu`로 바꾼다.

## 5. Docker와 웹 작업실 구조

**Windows에서는 실행 버튼과 브라우저를 사용하고, Python 계산은 Docker의 Linux 컨테이너에서 한다.**

```mermaid
flowchart LR
    PC["Windows PC<br/>Start-Workbench.cmd / 브라우저"] --> WEB["웹 편집기·작업실<br/>8081"]
    PC --> VIZ["Kedro Viz<br/>8080"]
    PC --> FLOW["MLflow<br/>5000"]
    WEB --> JOB["실험 설정·작업 요청 파일"]
    JOB --> WORKER["worker / worker-cpu<br/>Kedro 실행"]
    WORKER --> DATA["호스트 data 폴더<br/>원천·실험 결과·모델"]
    WORKER --> FLOW
    WEB --> DATA
    WORKER --> GPU["NVIDIA GPU<br/>지원 작업에서 사용"]
    style PC fill:#e3f2fd,stroke:#1565c0
    style WEB fill:#f3e5f5,stroke:#7b1fa2
    style WORKER fill:#fff3e0,stroke:#ef6c00
    style DATA fill:#e8f5e9,stroke:#2e7d32
```

| 서비스 | 기본 접속 주소 | 용도 |
| --- | --- | --- |
| `viz` | `http://localhost:8080` | Kedro 흐름·영역·노드 역할 보기 |
| `editor` | `http://localhost:8081/editor` | 컬럼·전처리 규칙 편집, EDA·작업실 사용 |
| `mlflow` | `http://localhost:5000` | 실험별 조건·지표·파일·모델 기록 보기 |
| `worker` / `worker-cpu` | 브라우저 접속 없음 | 웹에서 요청한 학습 작업 실행 |
| `ml-pipeline` / `ml-pipeline-cpu` | 브라우저 접속 없음 | 명령으로 Kedro 작업 한 번 실행 |
| `api` / `api-cpu` | `http://localhost:8082` | 선택 실행하는 모델 시험 API. 컨테이너 내부 포트는 8000 |

포트가 사용 중이면 시작 도구가 안내한 실제 주소를 따른다.
제품 백엔드의 8000 포트와 파이프라인 시험 API의 8082 포트는 별도다.
시험 API의 `/healthz`는 서버 생존, `/readyz`는 모델·기록 저장소까지 준비됐는지 확인한다.

웹에서 **실험 만들기 → 설정 저장 → 실행 요청 → worker가 Kedro 실행 → 로그·결과 확인** 순서로 사용한다.
웹 실험은 `data/web_experiments/<실험ID>/`에 설정과 결과를 나누어 저장한다.
일반 CLI 실행의 기본 저장 위치는 아래 `data/` 지도와 같다.
MLflow는 각 실행의 설정·입력 지문·지표·보고서·모델 정보를 기록한다.

호스트의 `${DATA_DIR:-./data}`가 컨테이너의 `/app/data`에 연결된다.
현재 프로젝트 위치가 `D:\SHI_PJT2\ml-pipeline`이면 기본 데이터 위치는 그 아래 `data/`다.
컨테이너를 지워도 호스트에 저장된 자료는 남는다.

### CUDA를 매번 설치하지 않는 구조

```text
설치 환경 이미지                    앱 이미지
Python 3.13 + CUDA/PyTorch + 패키지  → 프로젝트 코드 설치 → 웹·학습 서비스 실행
CPU 환경 준비 때 Build-CPU.bat       평소 Start-Workbench.cmd (CPU)
GPU 환경은 Build-CUDA.bat            GPU 실행은 Start-Workbench.cmd -Gpu
```

환경이 이미 있고 설치 목록이 맞으면 재사용한다. 첫 실행 또는 환경 변경 때는 다운로드가 필요하다.
자세한 층 분리·검사 방식은 [설치 환경 설명](docs/operations/runtime-images.md)을 참고한다.

## 6. 폴더와 수정 위치

```text
ml-pipeline/
├─ ARCHITECTURE.md                 ← 이 문서
├─ conf/base/                     ← 공통 설정·데이터 저장 주소
├─ conf/local/                    ← 내 PC 설정·웹 편집 결과
├─ src/ml_pipeline/
│  ├─ pipelines/
│  │  ├─ data_processing/          ← 원천 읽기·전처리
│  │  ├─ cache_building/           ← 임베딩·군집·답변 캐시
│  │  ├─ verifier_training/        ← 후보 특징·LightGBM 학습
│  │  ├─ evaluation/               ← 기준 선택·시험 평가·시뮬레이션
│  │  ├─ analysis_reporting/       ← EDA·여러 모델 비교·보고서
│  │  └─ parameter_sweep/          ← 값별 반복 학습·검증 곡선
│  ├─ preprocessing/methods/       ← 교체 가능한 전처리 방법
│  ├─ modeling/                   ← 모델 조건·후보 구조·채택선·스윕 공통 도구
│  ├─ jobs/                       ← 학습·전처리 실행기·공통 상태/저장
│  ├─ web/                        ← 편집기·작업실 서비스, routes/에 HTTP API
│  ├─ mlops/                      ← MLflow·등록·전달·교체 검증
│  └─ resources/                  ← editor/·workbench/·eda/·viz/ 화면 파일
├─ src/semcache_core/              ← 백엔드 공유 판정 코드
├─ requirements/                  ← 설치 목록
├─ docker/                        ← 설치 환경·컨테이너 시작 코드
├─ scripts/                       ← 실행·배포·포장 도구
├─ tests/                         ← 동작 검증
├─ docs/                          ← 상세 사용법
└─ data/                          ← 원천·모델·결과·실험 기록
```

컬럼·학습 수치 변경은 설정이나 웹에서 한다. 새 전처리 알고리즘은 `preprocessing/methods/`에 추가한다.
작업 자체를 추가·삭제하면 `nodes.py`와 `pipeline.py`를 바꾸고, 저장 결과가 바뀌면 `catalog.yml`도 맞춘다.
학습과 추론이 함께 사용하는 전처리·특징 규격은 `semcache_core`와 전달 검증까지 같이 맞춰야 한다.

### 데이터 저장 지도

| 폴더 | 내용 |
| --- | --- |
| `data/01_raw/shop/` | 사용자가 넣는 원천 ZIP/CSV |
| `data/01_raw/` | 최신 의도 통합표 `intent_merge_20261008.json`, 답변 교정표 `template_fixes.csv` |
| `data/02_intermediate/` | 문의·답변 중간 표, 교정 전 캐시 |
| `data/03_primary/` | 전처리 완료 표 |
| `data/04_feature/` | 임베딩 배열·재사용 임베딩 캐시 |
| `data/05_model_input/` | 역할별 입력 표·11개 후보 특징 |
| `data/06_models/` | 캐시·검색 벡터·판정 모델·기준·메타데이터·BGE 다운로드 파일 |
| `data/06_models/research/` | 비교 실험 모델·선택 기록 |
| `data/08_reporting/` | 평가 CSV/JSON·EDA·비교 보고서·백엔드 시뮬레이션 |
| `data/09_tracking/` | MLflow 저장소·시험 API 기록·교체 기록/잠금 |
| `data/10_delivery/<버전>/` | 검증 후 백엔드에 전달하는 버전별 모델 묶음 |
| `data/web_experiments/<실험ID>/` | 웹 실험별 설정·작업 상태·로그·결과 |

실제 고객 자료·학습 모델·로컬 설정은 Git에 올리지 않는다.
Git과 소스 ZIP은 코드·공통 설정·설명서·실행 도구를 전달한다.

## 7. 백엔드에는 무엇을 넘기나?

`semcache_core` 패키지와 다음 모델 폴더를 같은 규격으로 전달한다.

```text
data/10_delivery/<버전>/
├─ meta.json                     ← 버전·환경·특징 규격·파일 지문
├─ thresholds.json               ← 실제 운영 채택 기준
├─ cache.parquet                 ← 대표 문의·답변
├─ cache_emb.npy                 ← 대표 문의 검색 벡터
├─ verifier_lgbm.txt             ← 추론용 LightGBM 모델
└─ validation/
   ├─ sample_10.csv              ← 담당자가 확인한 공식 10건
   └─ expected.json              ← 10건의 기대 결과
```

학습 내부의 `verifier_lgbm.pkl`은 전달 시 LightGBM 기본 형식인 `.txt`로 내보낸다.
학습 내부 평가용 `thresholds.json`과 전달용 파일은 형식이 다르다. 전달용에는
`similarity_filter: null`, `policies.all.verifier: <실제 선택 기준>`을 넣는다.
현재는 **전체 문의 정책 `all` 하나**로 시작하며, 공통 유사도 통과선을 추가하지 않는다.

백엔드의 판정 호출:

```python
from semcache_core import load

engine = load("models/release-001", device="cpu")
result = engine.recommend(text="영업시간 알려주세요", category="매장정보")
```

실제 문의 처리 흐름:

```text
백엔드 문맥 필터
  → semcache_core: 전처리 → BGE 벡터 → 가까운 캐시 → 11개 특징 → 모델 점수
  → 점수 ≥ 운영 기준: 캐시 답변 후보 채택
  → 점수 < 운영 기준: 미채택 후보를 참고해 백엔드에서 LLM 처리
  → 백엔드에서 DB 기록·사용자 피드백 처리
```

판정 결과는 `hit`, `similarity`, `hit_prob`, `cluster`, `templates`, `policy` 등을 포함한다.
비어 있거나 중복된 답변은 제거하고, 미채택이어도 후보 정보를 반환한다.
문맥 판단·LLM 호출·제품 PostgreSQL 기록은 제품 백엔드가 맡는다.
파이프라인 시험 API의 SQLite 기록은 제품 PostgreSQL과 별도다.

### 운영 교체 순서와 남은 확인

**파일 생성 → 후보 모델 등록 → 품질·공식 10건 검증 → 승인 → 백엔드 교체 → 준비 상태·버전 확인 → 운영 별칭 승격**.
교체 도구는 잠금과 작업 기록을 남기고 실패 시 이전 모델·별칭으로 복구하는 흐름을 갖는다.

규격 확정 `contract_confirmed`, 품질 정책 확정 `quality_policy_confirmed`의 기본값은 `false`다.
실제 공식 10건·기대값, 최종 모델·기준, 백엔드 연결 주소를 담당자와 확정해야 운영 전달·교체를 완료할 수 있다.
현재 작업 공간에는 제품 백엔드·프런트엔드 코드가 없으므로 제품 전체 연결 완료를 의미하지 않는다.

세부 절차: [전달·교체 규격](docs/contracts/handoff.md) · [판정 패키지](docs/reference/core.md) · [MLOps](docs/operations/mlops.md).

## 8. 더 읽을 문서

- [작업실 사용법](docs/guides/workbench.md): 자료 선택·실험 실행·비교.
- [노드 설명](docs/reference/nodes.md): 함수별 입력·작업·출력.
- [모델 설정](docs/models/model-settings.md): 모델마다 다른 조건 편집.
- [제품 아키텍처 검토](docs/history/architecture-review.md): 제품 역할과 파이프라인 역할의 연결.
- [문서 목록](docs/README.md): 나머지 사용법 찾아보기.

## 임베딩 모델 준비

전체 학습 예약 전에 완성된 모델 캐시를 확인한다. 없으면 작업실에서 로컬 폴더 또는 다운로드를 선택한다. 웹은 파일 목록만 검사하고, 학습 실행기가 다운로드/파일 지문을 처리한다. 선택은 실험 설정에 저장된다. 빠른 비교는 기존 벡터를 사용한다. 자세한 경로와 백엔드 조건은 [임베딩 모델 안내](docs/models/embedding-models.md).

사용자 전처리 규칙은 [규칙 편집·A/B 비교 안내](docs/guides/preprocessing-rules.md)를 참고하세요. 짝짓기·문장 정리·답변 틀·중복·의도 통합을 화면에서 고르고, 규칙을 저장하여 같은 실행 코드로 미리보기·전체 처리를 합니다.

## 파라미터 변화 비교

```mermaid
flowchart LR
    T[기존 T 후보] --> S[선택 모델 × 범위의 모든 값 학습]
    C[항목·시작·끝·간격 / 나머지 고정 조건] --> S
    S --> V[같은 val 후보로 지점별 평가]
    V --> R[그래프 · CSV · PNG · MLflow 지점 기록]
```

`parameter_sweep`은 T/val 후보와 설정만 입력으로 받는다. 전처리·임베딩을 반복하지 않으며 test를 읽지 않는다. 모든 점은 새 모델의 독립 학습이다. 결과는 실험별 `08_reporting/sweep/`에 저장하고 서비스 모델로 자동 등록·교체하지 않는다. [화면·평가 조건·코드 위치](docs/models/parameter-sweep.md).

코드의 실제 수정 위치·호환 입구는 [코드 구조 안내](docs/reference/code-layout.md)에 정리했다.
