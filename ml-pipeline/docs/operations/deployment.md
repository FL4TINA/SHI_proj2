# Docker 배포

처음에는 `Build-CPU.bat` 또는 `Build-CUDA.bat`로 설치 환경을 명시적으로 준비합니다. 평소에는 **`Start-Workbench.cmd`**(CPU) 또는 **`Start-Workbench.cmd -Gpu`**(GPU)로 코드와 서버를 갱신합니다. Start는 패키지를 자동 설치하지 않습니다. `Start-Workbench-CPU.cmd`는 CPU 실행용 호환 버튼입니다.
웹에서 자료 준비·전처리 편집·학습·결과 비교를 진행합니다. [작업실 사용법](../guides/workbench.md).

아래는 개별 서비스나 공개 이미지를 직접 다루는 방법입니다.

Python 3.13 + MLflow와 기존 결과 등록은 [MLOps 설명서](mlops.md)의 `Deploy-MLOps.ps1`을 사용합니다.

## 1. 내 컴퓨터 또는 서버에서 실행

소스에서 이미지를 빌드할 때는 BuildKit/Buildx가 필요합니다. Docker Desktop에는 포함되어 있습니다.
공개 이미지를 pull해서 실행할 때는 Docker와 Compose만 있으면 됩니다.

아래 Compose 직접 빌드는 **웹 설치 환경이 이미 준비된 뒤** 실행합니다. 준비되지 않았다면 [설치 환경 안내](runtime-images.md)를 먼저 따릅니다.

```bash
docker compose up -d --build viz
```

웹 주소는 `http://localhost:8080`입니다. 외부 사용자는 서버 IP와 같은 포트로 접속합니다.
이미지에는 실행 코드·공유 설정·기본 의도 규칙이 들어 있습니다.
원천 데이터·개인 설정·기존 학습 모델·이전 Docker 디스크는 들어가지 않습니다.
첫 웹 실행에는 GPU나 데이터가 필요 없습니다.

Windows 별도 배포 도구(필요하면 설치 환경도 준비하는 명시적 준비 명령):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File ".\scripts\Deploy.ps1" -WithTraining
# CPU 학습 이미지를 준비하는 환경
powershell -NoProfile -ExecutionPolicy Bypass -File ".\scripts\Deploy.ps1" -WithTraining -Cpu
```

Linux/macOS:

```bash
bash scripts/deploy.sh
# NVIDIA GPU가 있는 Linux 서버
bash scripts/deploy.sh --with-training
# GPU 없는 환경
bash scripts/deploy.sh --with-training --cpu
```

Linux에서는 학습용 바인드 폴더의 소유 UID/GID와 이미지 사용자가 맞아야 합니다.
위 스크립트는 일반 사용자 실행 시 현재 UID/GID를 빌드에 전달합니다.
직접 실행하는 경우 `PIPELINE_UID`, `PIPELINE_GID`를 실제 데이터 소유자에 맞춰 설정합니다.
Windows 기본값은 1001:1001입니다.

## 2. GPU 확인과 실행

```powershell
docker compose run --rm ml-pipeline python -c "import torch; assert torch.cuda.is_available(); print(torch.cuda.get_device_name(0))"
docker compose run --rm ml-pipeline
```

CUDA 12.6용 PyTorch 2.11.0을 기본으로 설치합니다. BGE 문의·답변 임베딩은 GPU를 쓰고,
전처리·PCA·DBSCAN·LightGBM은 CPU로 실행합니다. CPU 서비스는 CPU용 PyTorch를 별도로 설치합니다.
첫 학습에서는 BGE 모델을 다운로드합니다.
원천 ZIP/CSV는 `data/01_raw/shop/`에 넣고 전처리합니다. 완성 QA Parquet가 있다면 `data/01_raw/prepared/shop_qa.parquet` 또는 웹 업로드를 사용하며 원천 자료 없이 학습할 수 있습니다. [완성 데이터 규격](../guides/prepared-data.md).

Viz와 학습은 `viz-history` 볼륨을 공유하므로 앞으로 실행하는 학습의 상태·통계를 Viz에서 읽을 수 있습니다.
학습이 끝난 후 최신 기록을 읽게 하려면 `docker compose restart viz`를 실행합니다.
기존 Viz 설치 전 실행의 과거 기록은 소급 생성되지 않습니다.
`docker compose down`은 데이터와 Viz 볼륨을 유지합니다.

## 3. 이미지 저장소에 공개

먼저 사용할 Docker Hub 또는 GHCR 계정으로 로그인합니다.
아래 예제의 계정/경로를 실제 사용하는 저장소 경로로 바꿉니다.

```powershell
docker login
powershell -NoProfile -ExecutionPolicy Bypass -File ".\scripts\Publish.ps1" -ImagePrefix "YOUR_ACCOUNT/shi-ml-pipeline" -IncludeGpu -IncludeCpu -Push
```

Linux/macOS:

```bash
docker login
bash scripts/publish.sh your_account/shi-ml-pipeline --gpu --cpu --push
```

스크립트는 `0.8.0-viz`, `0.8.0-mlflow`, `0.8.0-gpu`, `0.8.0-cpu` 태그로 선택한 이미지를 빌드·전송합니다.
`-Push` / `--push`가 없으면 로컬 빌드만 합니다.
공개 저장소로 설정하면 다른 사람이 로그인 없이 pull할 수 있습니다.
GHCR은 `docker login ghcr.io` 후 `ghcr.io/계정/프로젝트` 형식의 경로를 사용합니다.

배포할 때 `compose.release.yaml`과 생성된 `dist/images.env`를 전달합니다.
받는 사람은 실행 폴더에서:

```bash
docker compose --env-file images.env -f compose.release.yaml up -d viz
# 학습도 실행하려면 먼저 data/01_raw/shop에 원천 ZIP을 준비
mkdir -p data conf/local
docker compose --env-file images.env -f compose.release.yaml run --rm ml-pipeline
```

공개 이미지의 공유 설정은 이미지 안에 들어 있습니다. 설정 값을 바꾸려면 Kedro `--params`를 사용합니다.
새 방법 파일이나 새로운 기본 설정을 배포할 때는 이미지를 다시 빌드하고 새 태그로 공유합니다.

## 4. 코드 압축파일 공유

```bash
python scripts/package_release.py
```

`dist/ml-pipeline-0.9.9.zip`에는 소스·설정·문서·Docker 실행 파일·테스트와 SHA-256 목록이 들어갑니다.
받는 사람은 압축을 풀고 `Start-Workbench.cmd`를 더블클릭합니다. GPU가 없으면 `Start-Workbench-CPU.cmd`를 사용합니다.
자료 업로드·컬럼 편집·실제 학습·결과 비교는 열린 웹 작업실에서 진행합니다. [작업실 안내](../guides/workbench.md).
현재 원천 데이터와 학습 모델은 별도로 유지되며 이 압축파일에 포함하지 않습니다.

## 5. 자주 쓰는 명령

```bash
docker compose logs -f viz
docker compose restart viz
docker compose down
docker compose -f compose.yaml -f compose.dev.yaml up -d --build viz
```

기존 개발 컨테이너의 4141 포트와 별도로 새 배포 Viz는 8080을 사용합니다.
포트는 `.env.example`을 `.env`로 복사한 뒤 `VIZ_PORT`에서 바꿀 수 있습니다.

공식 자료: [Compose 운영 배포](https://docs.docker.com/compose/how-tos/production/),
[GPU 연결](https://docs.docker.com/compose/how-tos/gpu-support/).

로컬 `Start-Workbench`는 `CheckOnly`로 기존 설치 환경을 확인하며 자동 설치하지 않습니다. 처음 준비하거나 환경을 갱신하려면 `Build-CPU.bat` 또는 `Build-CUDA.bat`를 직접 실행합니다. 로컬 앱 태그는 고정하고 배포 릴리스 태그는 별도로 사용합니다.
