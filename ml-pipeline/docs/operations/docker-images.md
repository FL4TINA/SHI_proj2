# Docker 이미지와 실행 역할

**이미지는 실행 도구 상자, 컨테이너는 그 상자로 돌아가는 프로그램입니다.** Compose가 여러 프로그램을 함께 실행합니다. 이미지를 하나로 합치는 것은 아니며 로컬 작업실에는 쿠버네티스가 필요하지 않습니다.

## 현재 앱 이미지

| 이미지 | 사용하는 서비스 | 역할 |
| --- | --- | --- |
| `shi-ml-pipeline:viz` | `viz`, `editor` | Kedro 흐름도 + 작업실·전처리 편집·EDA 웹 |
| `shi-ml-pipeline:mlflow` | `mlflow` | 실험 조건·지표·파일·모델 버전 기록 |
| `shi-ml-pipeline:cpu` | `ml-pipeline-cpu`, `worker-cpu`, `api-cpu` | CPU 전처리·임베딩·학습, 선택적 모델 판정 API |
| `shi-ml-pipeline:gpu` | `ml-pipeline`, `worker`, `api` | GPU BGE 임베딩과 학습 실행 환경, 선택적 GPU 판정 API |

Start 기본 실행은 `mlflow + viz + editor + worker-cpu`입니다. `-Gpu`는 `worker`를 사용합니다. 작업실의 장치 기본값은 `auto`이고 실행 가능한 실행기에서 정합니다. 직접 선택한 CPU/GPU 실행기가 없으면 학습을 차단합니다. API는 `serving`/`serving-cpu` 또는 시험용 Preview로 따로 켭니다. Start 기본 실행에 판정 API는 포함되지 않습니다.

GPU 이미지 안에서도 전처리·PCA·DBSCAN·기본 LightGBM 계산은 CPU입니다. GPU의 주요 용도는 BGE 임베딩입니다. 같은 BGE를 CPU에서 사용해도 재학습하지 않습니다. 빠른 후보 비교는 저장한 특징을 재사용하므로 BGE를 다시 계산하지 않을 수 있습니다.

## 패키지를 보관하는 바탕 이미지

| 환경 이미지 | 보관하는 것 |
| --- | --- |
| `shi-ml-runtime:py313-web-v1` | Python 3.13·웹·EDA·Viz·MLflow 패키지, Torch/CUDA 없음 |
| `shi-ml-runtime:py313-cpu-torch211-v1` | CPU PyTorch·BGE·ML 학습 패키지 |
| `shi-ml-runtime:py313-cu126-torch211-v1` | CUDA 12.6용 PyTorch·BGE·ML 학습 패키지 |

환경 위에 앱 코드만 얹습니다. 공유 레이어 때문에 화면의 이미지 용량을 모두 더한 값과 실제 디스크 사용량은 다릅니다. BGE 가중치·원천·학습 결과는 `data/`에 있고 이미지에 넣지 않습니다. `.env`의 이미지 설정을 바꾸면 태그도 달라질 수 있습니다.

## 평소 실행과 정리

최초 CPU는 `Build-CPU.bat`, GPU는 `Build-CUDA.bat`로 준비합니다. 평소에는 `Start-Workbench.cmd` 또는 `Start-Workbench.cmd -Gpu`만 실행합니다. Start는 환경을 자동 설치하거나 가져오지 않습니다. [환경 재사용·설치 조건](runtime-images.md).

`shi-ml-pipeline:0.3.0-gpu` 같은 구형 태그와 `shi-kedro:before-d-*` 같은 개발 스냅샷은 현재 앱 태그와 별개입니다. 구형 이미지도 API·SSH 등 실행 중인 컨테이너가 사용하면 필요할 수 있습니다. 아래 명령으로 연결을 확인한 뒤 사용하지 않는 컨테이너와 이미지만 정리합니다.

```bash
docker ps -a --filter ancestor=shi-ml-pipeline:0.3.0-gpu --format "{{.Names}} {{.Status}} {{.Image}}"
```

`unhealthy`는 준비 상태 검사 실패이지 미사용 판정이 아닙니다. 진단은 [실패 원인 확인](../guides/debugging.md)을 따릅니다. `shi-ml-runtime:*`를 지우면 이후 패키지를 다시 준비해야 합니다. 작업실에서 프로젝트 파일을 정리하는 작업은 Docker 이미지를 삭제하지 않습니다.

CPU는 임베딩이 느릴 수 있습니다. 현재 CPU float32/GPU float16 계산이므로 같은 가중치라도 장치 전환 후 결과가 완전히 같다고 보장하지 않습니다. PC별 비교에는 데이터·BGE 지문·장치·패키지·학습 조건을 맞춥니다.
