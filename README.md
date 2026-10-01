# SHI_proj2

학생의 생성형 AI 사용 데이터를 분석하는 Kedro 프로젝트입니다.
Docker Compose로 동일한 Python 환경에서 파이프라인을 실행합니다.

## Docker로 실행 (권장)

1. [Docker Desktop for Windows](https://docs.docker.com/desktop/setup/install/windows-install/)를 설치하고 실행합니다. WSL 2 기반 Linux 컨테이너를 사용합니다. 설치 과정에서 재부팅을 요청하면 재부팅합니다.
2. 새 PowerShell 터미널에서 프로젝트 폴더로 이동한 뒤 확인합니다.

   ```powershell
   docker --version
   docker compose version
   docker info
   ```

3. 이미지를 빌드하고 파이프라인을 실행합니다.

   ```powershell
   docker compose build
   docker compose run --rm kedro
   ```

첫 빌드는 Python 이미지와 패키지를 내려받으므로 인터넷 연결이 필요합니다.
호스트 PC에는 Python이나 Kedro를 별도로 설치하지 않아도 됩니다.
실행 결과는 `data/08_reporting/dataset_summary.json`에 저장됩니다.
행/열 수, 중복 행 수, 결측치 수와 주요 수치형 열의 평균·최솟값·최댓값을 포함합니다.

특정 파이프라인을 선택하거나 컨테이너 셸을 열 수 있습니다.

```powershell
docker compose run --rm kedro kedro run --pipeline=data_overview
docker compose run --rm kedro sh
```

`src/`와 설정은 호스트 파일을 연결하므로 수정 후 바로 다시 실행할 수 있습니다.
`pyproject.toml`의 의존성을 바꾸면 `docker compose build`를 다시 실행합니다.
컨테이너는 파이프라인 실행이 끝나면 종료되는 배치 작업입니다.

## 로컬 Python으로 실행 (선택)

Python 3.12 설치 후 프로젝트 폴더에서 실행합니다.
가상환경 실행 파일을 직접 사용하므로 PowerShell 활성화 정책 변경이 필요 없습니다.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\kedro.exe run
```

## 프로젝트 구조

```text
conf/base/                  # 공유 데이터 카탈로그와 파라미터
conf/local/                 # 개인 설정 및 자격증명 (Git 제외)
src/shi_proj2/              # Kedro 설정, 레지스트리, 파이프라인
data/08_reporting/          # 실행 결과 (Git 제외)
ai_student_impact_dataset.csv  # 기존 원본 데이터
pyproject.toml              # Python 의존성과 Kedro 메타데이터
Dockerfile                 # Python 3.12 실행 이미지
compose.yaml               # 개발용 파일 연결 및 실행 설정
```

원본 CSV는 기존 위치에서 읽습니다. 데이터 파일을 이동하면
`conf/base/catalog.yml`, `Dockerfile`, `compose.yaml`의 경로를 함께 변경합니다.
개인 설정과 자격증명은 `conf/local/`에 두고 공유 설정에는 저장하지 않습니다.

## 문제 해결

- `docker` 명령을 찾지 못하면 Docker Desktop 설치 후 터미널을 새로 엽니다.
  사용자별 설치 경로가 PATH에 없다면 현재 PowerShell에서 아래를 실행한 뒤 다시 시도합니다.

  ```powershell
  $env:Path += ";$env:LOCALAPPDATA\Programs\DockerDesktop\resources\bin"
  docker --version
  ```

- Docker 엔진 연결 오류가 나면 Docker Desktop이 실행 중인지 확인합니다.
- WSL 관련 오류는 [Docker의 Windows 설치 안내](https://docs.docker.com/desktop/setup/install/windows-install/)에 따라 WSL 2와 가상화 설정을 확인합니다.

참고: [Kedro 프로젝트 구조](https://docs.kedro.org/en/stable/getting-started/kedro_concepts/).
