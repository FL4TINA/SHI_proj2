# 설치 목록

Docker 빌드는 아래 목록으로 Python 3.13 환경을 만듭니다. 보통은 시작 파일만 실행하면 됩니다.

| 파일 | 용도 |
| --- | --- |
| `requirements-web.lock.txt` | 웹·EDA·MLflow 이미지의 고정 버전 목록 |
| `requirements-training.lock.txt` | 학습 이미지의 고정 버전 목록 |
| `requirements.txt` | 핵심 파이프라인 패키지 목록 |
| `requirements-viz.txt` | Kedro Viz 추가 패키지 |
| `requirements-embedding.txt` | 임베딩용 PyTorch·Sentence Transformers |

CPU/GPU에 맞는 PyTorch는 `docker/Dockerfile.runtime`에서 먼저 설치하고 학습 목록을 적용합니다.
루트 `Dockerfile`은 준비된 환경 위에 앱 코드만 설치합니다. 기본 시작은 CPU 환경이며 CUDA를 설치하지 않습니다.
소스 패키지 설치 조건은 루트 `pyproject.toml`에도 정의되어 있습니다.
버전을 바꾸면 해당 lock 파일과 `pyproject.toml`의 조건도 함께 확인합니다.
