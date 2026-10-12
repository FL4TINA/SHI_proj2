# Python 3.13과 MLflow 운영

전달 규격 2의 공식 검증·Bearer 인증·품질 확정 절차는 [전달 가이드](../contracts/handoff.md)가 기준이다. 신규 학습과 백엔드는 공유 판정 패키지 [semcache_core](../reference/core.md)를 사용한다.

## 무엇이 연결됐나

```mermaid
flowchart LR
  D[원천 ZIP / CSV] --> K[Kedro 전처리 · 임베딩 · 학습 · 평가]
  K --> R[EDA 그림 · 모델 비교 · 결과 문서]
  K --> M[MLflow: 설정 · 코드/자료 해시 · 성능 · 실행 상태]
  R --> M
  M --> C[Registry candidate: 모델 구성품 묶음]
  C --> G{테스트 성능 기준 확인}
  G -->|통과 후 promote| P[champion: 배포 모델]
  G -->|미달| W[candidate: 시험과 개선]
  P --> A[API: 문의를 받아 답변 후보 추천]
  A --> H[사람이 답변 검토]
  A --> O[지연 시간 · 추천 비율 · 분포 변화]
  O --> M
  P --> B[previous: 이전 승인 버전 복구]
```

Python 3.13은 **새 Docker 이미지 안**에서 실행합니다. Windows는 Docker 명령을 전달합니다.
기존 `shi-kedro` 컨테이너/가상환경의 Python을 강제로 교체하지 않습니다.
`.python-version`과 `pyproject.toml`이 버전을 지정하고 두 lock 파일이 의존성을 고정합니다.
GPU PyTorch는 CUDA 12.6 wheel, CPU 이미지는 CPU wheel을 사용합니다.
다음 학습의 BGE 커밋은 `parameters_model.yml`에서 고정합니다. 설정 해시가 달라져 첫 재학습에서 벡터를 다시 계산할 수 있습니다.
과거 모델에는 학습 BGE 커밋이 없었습니다. 등록할 때 로컬 캐시의 현재 스냅샷으로 배포를 고정하고,
과거 학습 커밋은 확인되지 않았다는 표시를 모델 메타데이터에 보존합니다.
이 표시가 있는 모델은 연구용으로 보관할 수 있지만 운영 승격할 수 없습니다.
새 캐시 생성은 `cache_provenance.json`에 생성 커밋과 실제 내용/행 순서 지문을 저장하고,
후속 학습은 이를 대조합니다.

MLflow 서버가 SQLite DB와 파일 저장소를 함께 관리하고 클라이언트는 HTTP로 기록합니다.
[공식 tracking 서버 구조](https://mlflow.org/docs/latest/self-hosting/architecture/tracking-server/).

## 처음 실행: 기존 결과를 재학습 없이 등록

PowerShell에서 두 줄을 각각 실행합니다.

```powershell
cd D:\SHI_PJT2\ml-pipeline
powershell -NoProfile -ExecutionPolicy Bypass -File ".\scripts\Deploy-MLOps.ps1" -ImportExisting
```

GPU 없는 PC는 `-Cpu`를 추가합니다.
호스트 포트가 다른 프로그램과 겹치면 스크립트가 빈 포트를 골라 `.env`에 저장합니다.
8081 등 다른 서비스가 사용할 포트도 피합니다. 이미 정상 실행 중인 같은 서비스의 포트는 유지합니다.
접속 주소는 스크립트 마지막에 표시된 값을 사용합니다.
이미 빌드했다면 `-SkipBuild`를 추가해 이미지 재빌드 없이 재시도할 수 있습니다.
시작 실패 때 원래 Docker 오류·컨테이너 상태·앱/healthcheck 로그를 `.viz/deploy-failure-*.log`에 남깁니다.
모델 결과가 없는 새 사용자는 `-ImportExisting`을 빼고 원천 자료를 넣은 뒤 학습합니다.

```powershell
docker compose run --rm ml-pipeline
```

MLflow `http://localhost:5000` → Experiments → `shi-shop-qa`에서 실험을 비교합니다.
Models → `shi-semantic-cache`에서 등록 버전과 candidate/champion/previous를 봅니다.
Viz는 8080, 편집기/EDA는 `http://localhost:8081/editor/eda`입니다.

## 기존 결과의 시험용 API

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File ".\scripts\Deploy-MLOps.ps1" -ImportExisting -Preview
```

`http://localhost:8082/docs`에서 `/suggest`를 열고 아래 입력을 실행합니다.

```json
{"queries": [{"text": "배송은 언제 되나요?", "category": "식품"}]}
```

입력은 문의 `text`와 업종 `category`입니다. 업종 이름은 캐시에 있는 값과 맞춰야 합니다.
결과는 유사도·재사용 확률·추천 여부·답변 틀·채워야 할 항목입니다.
학습에서 쓰던 `intent` 정답을 사용자의 입력으로 받지 않습니다.
추천된 답변에도 사람이 확인해야 하며, 발송 전에 날짜/상품/금액 등 빈 항목을 채웁니다.
한 요청은 1~64개, 문의 한 개는 최대 2,000자입니다.

`-Preview`는 candidate를 시험합니다. 정식 모델 champion을 바꾸지 않습니다.
서비스는 시작할 때 버전을 고정합니다. 별명을 바꾼 뒤 API를 재생성하거나,
설정한 관리자 토큰으로 `/admin/reload`를 호출해 점검 후 교체합니다.
실패하면 기존 모델을 유지합니다. 실제 채팅 백엔드 연결은 [전달 준비](../contracts/handoff.md)를 참고합니다.

## 정식 배포와 이전 버전 복구

기준: `conf/base/parameters_mlops.yml`의 `promotion`.
기본값은 테스트 정밀도 ≥ 0.95, 적중률 ≥ 0.01, 재사용 승인 건수 ≥ 100입니다.
validation에서 목표를 달성했는지와 test 평가인지도 확인합니다.
정밀도는 **의도 레이블 기준**입니다. 실제 답변의 정확성은 별도 사람 검토가 필요합니다.
`require_human_review: true`를 사용하면 평가의 `human_review_status: approved`도 요구합니다.

**현재 기존 결과: 정밀도 0.949924492 → 0.95 기준 미달 → 정식 승인 거절.**
화면에서 95.0%로 반올림돼 보여도 기준을 통과한 것으로 처리하지 않습니다.
아래 버전 번호는 예시입니다. status/UI에서 실제 번호를 확인해 사용합니다.

```powershell
docker compose run --rm ml-pipeline python -m ml_pipeline.ops status
docker compose run --rm ml-pipeline python -m ml_pipeline.ops promote --version 2
docker compose up -d --build --force-recreate api
```

`promote`가 실패하면 champion을 바꾸지 않습니다. 기존 API는 그대로 유지합니다.
시험 후 같은 PowerShell 세션에 `MLFLOW_MODEL_URI`를 직접 설정했다면 정식 배포 전에 지웁니다.
`-Preview` 스크립트는 자체 설정을 끝난 뒤 복원합니다. `.env` 기본값은 champion입니다.

```powershell
Remove-Item Env:MLFLOW_MODEL_URI -ErrorAction SilentlyContinue
docker compose run --rm ml-pipeline python -m ml_pipeline.ops rollback
docker compose up -d --force-recreate api
```

이전에 승인한 모델이 있어야 rollback할 수 있습니다. 처음 등록한 버전에는 previous가 없습니다.
CPU에서는 작업 서비스 `ml-pipeline-cpu`, API 서비스 `api-cpu`를 사용합니다.
별명은 MLflow의 모델 버전을 가리키는 이름입니다. [공식 Registry 별명 설명](https://mlflow.org/docs/latest/ml/model-registry/workflow/).

## 기록 위치와 모니터링

| 위치/기능 | 담는 내용 |
| --- | --- |
| `data/09_tracking/mlflow.db` | 실행/파라미터/지표/Registry 버전과 별명 |
| `data/09_tracking/artifacts/` | 코드·환경 목록·해시·그림·보고서·등록 모델 |
| `data/09_tracking/inference.sqlite` | 요청 시각·버전·업종·추천 여부·확률·지연 시간 |
| API `/health` | 모델과 BGE가 준비됐으면 200; 준비 실패는 503 |
| API `/readyz`, `/api/model` | 현재 준비 상태와 전달 모델 버전/Registry 번호 |
| API `/admin/reload` | 관리자 토큰 확인 후 새 모델 준비·교체. 실패하면 기존 모델 유지 |
| API `/monitoring` | 최근 1,000건 추천 비율·지연 시간·확률/유사도 PSI |
| API `/metrics` | Prometheus 형식의 같은 집계 숫자 |

API 운영 DB에는 문의/답변 원문을 저장하지 않습니다.
검토용 `review_*.csv`는 MLflow 기본 로그에서 제외합니다. 등록 모델은 추론에 필요한 답변 캐시를 포함합니다.
PSI는 학습 validation 후보의 분포와 최근 운영 분포를 비교합니다.
200건 이상 모였고 PSI ≥ 0.2이면 분포 변화 표시를 켭니다.
운영 분포에는 후보 미달 문의도 들어가므로 경고는 조사 신호입니다. 정밀도 하락의 증거는 아닙니다.
정답이 없는 운영 요청으로 정확도를 계산하지 않습니다.

운영 집계를 MLflow에 남길 때는 아래 명령을 직접 또는 작업 스케줄러에서 실행합니다.
버전 번호를 API `/health`와 맞춥니다. 이 명령은 자동 재학습하지 않습니다.
CLI 집계는 이용량·추천 비율·지연 시간을 기록하고 PSI는 API에서 확인합니다.

```powershell
docker compose run --rm ml-pipeline python -m ml_pipeline.ops monitor --version 2
```

서버 연결 실패 시 기본값은 학습을 멈추고 오류를 드러냅니다. 기록 없는 학습이 필요하다면
`conf/local/parameters_mlops.yml`에 `mlops: {enabled: false}`를 명시합니다.

## 백업과 코드 변경

설정은 `conf/base/parameters_mlops.yml`, 사용자 설정은 `conf/local/parameters_mlops.yml`에 둡니다.
주요 코드는 `tracking.py`(기록), `registry.py`(등록/승인/복구), `model_bundle.py`(추천),
`serving.py`(웹 API), `monitoring.py`(운영 통계), `ops.py`(운영 명령)입니다.
각 함수에 입력/처리/역할 주석을 달았습니다.

백업은 학습 작업이 끝난 뒤 API와 MLflow를 잠시 멈추고 `data/09_tracking/` 전체를 복사합니다.
DB만 복사하면 모델 파일이 빠집니다. 복사 후 같은 서비스들을 다시 실행합니다.
SQLite 저장소와 모델 파일은 Git/배포 ZIP에 포함하지 않습니다.

GitHub Actions는 Python 3.13 테스트·실제 MLflow 통합 검사·Docker 설정과 CPU 이미지 빌드를 수행합니다.
GitHub에 코드를 올리면 실행됩니다. 이 저장소를 `ml-pipeline` 단독 또는 상위 저장소 하위 폴더로 사용할 수 있습니다.
자동 모델 승인/자동 발송/자동 이미지 공개는 구성하지 않았습니다.
여러 서버·여러 운영자에게 공개할 때는 인증/TLS·원격 DB·파일 저장소와 배포 환경 설정을 추가합니다.
현재 MLflow/편집기/API는 Windows localhost에서 사용하는 구성입니다.
