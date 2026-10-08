# SHI ML Pipeline · 웹 실험 작업실

소상공인 상담 자료로 답변 재사용 모델을 만드는 프로젝트입니다.
**자료 선택 → 전처리/컬럼 편집 → 설정 변경 → 실제 학습 → 결과 비교**를 웹에서 진행합니다.
Kedro는 작업을 연결하고, MLflow는 실험 조건·성능·모델 버전을 기록합니다.

## 처음 쓰는 사람: 더블클릭으로 시작

1. GitHub에서 프로젝트를 내려받아 압축을 풉니다. Docker Desktop을 설치하고 실행합니다. Windows에서는 Linux 컨테이너 모드를 사용합니다.
2. NVIDIA GPU를 쓸 PC는 **`Start-Workbench.cmd`**, GPU 없는 PC는 **`Start-Workbench-CPU.cmd`**를 더블클릭합니다. Python은 컨테이너 안에 설치되므로 PC에 따로 설치할 필요가 없습니다.
3. 이미지 준비와 장치 확인이 끝나면 **웹 작업실이 브라우저에서 열립니다.** 첫 설치는 큰 학습 패키지와 이미지 다운로드 때문에 시간이 걸립니다.
4. 화면에서 자료를 선택하고 실험 이름과 조건을 바꾼 뒤 **이 설정으로 학습 시작**을 누릅니다. 완료된 실험 두 개를 선택하면 성능을 나란히 비교합니다.

| 사용자가 원하는 일 | 화면에서 하는 일 |
| --- | --- |
| 여러 모델·구조 비교 | **여러 모델 · 구조 비교**: LR·RF·XGBoost·CatBoost·LGB, 두/세 모델 앙상블, 조건부 캐스케이드를 같은 자료로 평가. **ModelMain 7행 + ModelDetail 상세 분류표** |
| 기존 결과로 모델 설정 비교 | **LightGBM 설정 비교**: 저장된 후보를 재사용해 LightGBM·임계값·평가를 다시 실행 |
| 새 자료로 처음부터 실행 | **전처리부터 전체 학습**: Train/Validation ZIP 또는 CSV 업로드 |
| 컬럼 이름 변경·컬럼 추가 | **선택한 자료의 컬럼 편집 · 미리보기** → 전처리 실행 → 완료 결과를 작업실에서 선택 |
| 자료 없이 사용법 연습 | **가상 상담 만들기** → 전체 학습. 실제 성능 확인용 자료가 아님 |
| 결과 확인·실험 비교 | 작업실의 정밀도·재사용 비율 차트와 실험 목록 |
| 세부 통계·기록·흐름 확인 | 상단 **EDA·흐름도**, 실험별 **MLflow 기록** 링크 |

작업실 기본 주소: **http://localhost:8081/editor/workbench**.
포트가 이미 사용 중이면 Windows 시작 도구가 빈 포트로 바꾸고 실제 주소를 안내합니다.
주소는 **Windows Chrome/Edge**에서 엽니다.

실제 고객 자료와 저장 모델은 GitHub/소스 ZIP에 넣지 않습니다. 받는 사람이 사용 권한이 있는 자료를 직접 넣습니다.
이 프로젝트는 **상담번호·발화 순서·문의/답변·의도 정답이 있는 상담 CSV 형식**을 처리합니다.
CSV 컬럼 이름이 다르면 화면에서 연결합니다. 임의 CSV를 자동으로 모든 종류의 모델에 맞춰 주는 도구는 아닙니다.
새 실험의 설정·로그·모델·평가는 `data/web_experiments/<실험ID>/`에 따로 저장됩니다.
학습을 완료해도 운영 모델을 자동 교체하지 않습니다. 가상 자료로 만든 모델은 배포 승인에서 제외합니다.
[작업실 사용법과 설정 설명](workbench.md). [여러 모델·앙상블·캐스케이드 비교](model-comparison.md).

Linux/macOS에서는 프로젝트 폴더에서 다음 한 줄을 실행합니다. GPU를 사용하려면 Linux와 NVIDIA Docker 지원이 필요합니다.

```bash
bash scripts/start-workbench.sh --cpu
```

## 명령으로 세부 작업하기

## Python 3.13 + MLflow 한 번에 준비

Windows PowerShell에서 두 줄을 각각 실행합니다.

```powershell
cd D:\SHI_PJT2\ml-pipeline
powershell -NoProfile -ExecutionPolicy Bypass -File ".\scripts\Deploy-MLOps.ps1" -ImportExisting
```

Python 3.13 이미지와 GPU 연산을 확인한 뒤 MLflow·Viz·편집기를 실행합니다.
`-ImportExisting`은 저장된 모델과 결과를 등록합니다. 임베딩/학습을 다시 실행하지 않습니다.
GPU 없는 PC에서는 `-Cpu`를 추가합니다. 시험용 추천 API도 열려면 `-Preview`를 추가합니다.
포트가 사용 중이면 빈 포트로 자동 변경하고 `.env`에 저장합니다. 실제 접속 주소는 실행 마지막에 표시합니다.
이미 빌드한 이미지는 `-SkipBuild`로 다시 빌드하지 않고 실행합니다.

| 주소 | 무엇을 보는 곳 |
| --- | --- |
| `http://localhost:5000` | 실험 설정·성능·보고서·모델 버전: MLflow |
| `http://localhost:8080` | Kedro 흐름도 |
| `http://localhost:8081/editor/eda` | 자료 탐색·통계·EDA |
| `http://localhost:8082/docs` | `-Preview` 또는 승인 모델 API 실행 후 추천 요청 |

학습할 때 적용 설정·코드/자료 해시·성능·그림·성공/실패 상태가 자동 기록됩니다.
학습/평가가 함께 끝나면 BGE 설정·캐시·LightGBM·임계값을 묶어서 candidate 버전으로 등록합니다.
정식 배포는 성능 확인 후 champion으로 선택합니다. 이전 승인 버전으로 복구할 수 있습니다.

현재 저장 모델의 테스트 정밀도는 **94.992%**로 기본 기준 **95%**에 못 미칩니다.
그래서 자동 승인하지 않습니다. `-Preview`는 사람 검토용 시험 실행이며 champion을 바꾸지 않습니다.
[운영 명령·승인·복구·모니터링·백업 설명](mlops.md).

## 웹으로 보기

프로젝트 폴더에서:

```powershell
docker compose up -d --build viz
```

접속: **http://localhost:8080**

원천 데이터나 GPU 없이 파이프라인 구조와 역할 설명을 볼 수 있습니다.
다른 사람은 같은 네트워크 또는 배포 서버의 `http://서버IP:8080`으로 접속합니다.
서버에서 사용하는 포트가 외부 접속을 허용해야 합니다.
웹 Viz는 기본적으로 원천 데이터 폴더를 연결하지 않습니다.

## 웹에서 전처리 편집

```powershell
docker compose up -d --build editor
```

접속: **http://localhost:8081/editor**

컬럼 이름 변경·새 컬럼 추가·원천 CSV 열 연결·전처리 방법 선택을 웹에서 수정합니다.
변경 전후를 미리 보고 설정을 저장하거나 전체 전처리를 실행할 수 있습니다.
웹 실행 결과는 `data/web_runs/<실행ID>/`에 저장하며 기존 결과를 덮어쓰지 않습니다.
데이터 탐색 화면 **http://localhost:8081/editor/eda**에서 결측치·값의 분포·문장 길이·숫자 통계·상관관계와 저장된 모델 평가를 확인합니다.
원천·기본 전처리 결과·완료된 웹 실행을 선택하고 비교할 수 있습니다. 그래프는 최대 50,000행의 앞부분 표본 기준입니다. [EDA 사용법](eda.md).
편집기는 localhost에 연결됩니다. 자세한 사용법: [웹 편집기](editor.md).

Windows에서 웹과 GPU 학습 이미지를 한 번에 준비하려면:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File ".\scripts\Deploy.ps1" -WithTraining
```

이 명령은 이미지를 빌드하고 GPU 연산을 점검한 뒤 Viz를 켭니다. 실제 학습은 아래 명령으로 실행합니다.

## 학습 실행

학습용 원천 ZIP은 아래에 넣습니다.

```text
data/01_raw/shop/
  라벨링데이터_train.zip
  라벨링데이터_validation.zip
```

현재 사용 중인 `data/`가 있으면 그대로 사용합니다. 기본 의도 통합표와 빈 답변 교정표는
파일이 없을 때만 자동 생성하며, 기존 파일을 덮어쓰지 않습니다.

```powershell
# GPU: 원천 자료 → 전처리 → 임베딩 → 캐시 → 학습 → 평가 → EDA/비교/보고서
docker compose run --rm --build ml-pipeline

# GPU 없는 환경: 같은 흐름을 CPU로 실행
docker compose run --rm --build ml-pipeline-cpu

# 전처리 결과가 있고 모델 단계만 다시 실행할 때
docker compose run --rm ml-pipeline kedro run --pipelines model_training --params embedding.device=cuda
```

저장된 후보·학습 결과가 있으면 BGE를 다시 돌리지 않고 보고서 분석만 실행합니다.

```powershell
docker compose run --rm --build ml-pipeline kedro run --pipelines research
```

전체 그림: `data/08_reporting/eda/`, 비교 결과/문서: `data/08_reporting/research/`.
웹 EDA의 **전체 EDA · 모델 비교 실험**에서 결과를 펼쳐 보고 CSV·문서를 다운로드합니다.
탐색 공간·검토 표본·비용 설정은 `conf/base/parameters_analysis.yml`. [보고서 기반 실행 방법](research.md).

모델과 보고서는 호스트의 `data/06_models/`, `data/08_reporting/`에 남습니다.
출력 경로가 같으면 새 결과로 교체됩니다. MLflow에는 실행별 설정·보고서와 등록된 모델 구성품이 남습니다.
문의 원문/검토용 표는 기본 실험 로그에서 제외하지만, 등록 모델에는 추천에 필요한 답변 캐시가 포함됩니다.

## 방법 교체 및 개발

방법 파일: `src/ml_pipeline/preprocessing/methods/`
선택 설정: `conf/base/parameters_data_processing.yml`의 `method`

코드를 바로 반영하며 실험할 때:

```powershell
docker compose -f compose.yaml -f compose.dev.yaml up -d --build viz
docker compose -f compose.yaml -f compose.dev.yaml run --rm --build ml-pipeline
```

기본 배포는 이미지 안의 코드를 사용합니다. 개발용 구성은 호스트 코드를 연결하고 Viz를 자동 갱신합니다.

## 폴더 역할

새 폴더 구조와 수정 위치는 [프로젝트 안내](../README.md)와 [코드 지도](../src/ml_pipeline/README.md)를 참고합니다.

| 폴더 | 역할 |
| --- | --- |
| `data/09_tracking/` | MLflow DB·모델/보고서 저장·API 운영 통계 |
| `src/ml_pipeline/pipelines/` | 전처리·캐시·학습·평가의 Kedro 노드 연결 |
| `src/ml_pipeline/preprocessing/methods/` | 교체 가능한 전처리 방법 |
| `conf/base/` | 데이터 경로와 실험 설정 |
| `docker/`, `compose*.yaml` | Docker 이미지와 배포 구성 |
| `scripts/` | 실행·이미지 공개·배포 압축파일 생성 |
| `requirements/` | Python 패키지 설치 목록 |
| `src/ml_pipeline/web/` | 웹 편집기·EDA·학습 작업실 |
| `src/ml_pipeline/mlops/` | 실험 기록·모델 등록·백엔드 전달 |
| `tests/` | 작은 테스트 데이터로 연결과 결과 검증 |
| `docs/` | 사용법과 방법 설명 |
| `data/` | 각 사용자 환경의 원천 데이터와 산출물 |

## 안내

- [배포 및 이미지 공유](deployment.md)
- [노드 함수와 쉬운 용어 설명](nodes.md)
- [전처리 입력과 출력](preprocessing.md)
- [전처리 방법 끼워 넣기](methods.md)
- [모델 구성과 평가 기준](model.md)
- [전체 EDA·모델 비교·결과 문서](research.md)
- [Viz 읽는 법](viz.md)
- [백엔드 전달 준비와 교체 연결](handoff.md)

실행 환경은 Docker Desktop 또는 Docker Engine + Compose + Buildx입니다.
GPU 학습은 NVIDIA GPU 연결이 필요하며 Windows Docker Desktop에서는 WSL 2 백엔드를 사용합니다.
실제 답변 적절성은 의도 라벨 일치율과 별도로 확인합니다.

## 테스트

```bash
python -m pip install -e '.[viz]'
python -m unittest discover -s tests -p 'test_*.py'
```
