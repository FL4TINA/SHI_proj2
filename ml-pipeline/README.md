# SHI ML Pipeline

**데이터 넣기 → 전처리 → 여러 모델 학습 → 결과 비교 → 승인 모델 전달.**
Kedro는 작업 순서를 연결하고, MLflow는 실험 조건·결과·모델 버전을 기록합니다.

## 실행

Docker Desktop을 켜고 아래 파일을 더블클릭합니다.

- NVIDIA GPU 있음: **`Start-Workbench.cmd`**
- GPU 없음: **`Start-Workbench-CPU.cmd`**

처음에는 실행 이미지와 학습 패키지를 내려받습니다. 준비가 끝나면 웹 작업실이 열립니다.
화면에서 자료 선택 → 설정 변경 → 학습 시작 → 완료된 실험 비교 순서로 사용합니다.
Windows Chrome/Edge에서 열고, 접속 주소는 시작 도구가 안내합니다.

Linux/macOS의 CPU 실행: `bash scripts/start-workbench.sh --cpu`.

## 폴더 지도

```text
ml-pipeline/
├─ Start-Workbench*.cmd   ← Windows 실행 버튼
├─ Dockerfile            ← 실행 환경 만들기
├─ compose*.yaml         ← 웹·학습·MLflow 함께 실행
├─ conf/                 ← 설정 바꾸는 곳
│  ├─ base/              ← 공통 기본값
│  └─ local/             ← 내 PC 설정 (Git 제외)
├─ src/ml_pipeline/      ← 실제 Python 코드
│  ├─ pipelines/         ← 전처리·캐시·학습·평가·분석의 nodes.py / pipeline.py
│  ├─ preprocessing/     ← 컬럼 규칙과 교체할 전처리 방법
│  ├─ web/               ← 컬럼 편집기·EDA·학습 작업실
│  ├─ mlops/             ← MLflow 기록·모델 등록·백엔드 전달·모니터링
│  └─ resources/         ← 웹 화면·스타일·기본 규칙 파일
├─ src/semcache_core/     ← 백엔드와 공유할 전처리·특징·판정 패키지
├─ requirements/         ← Python 패키지 설치 목록
├─ scripts/              ← 실행·배포·소스 ZIP 만들기
├─ docker/               ← 컨테이너 시작 스크립트
├─ tests/                ← 기능 검사
├─ docs/                 ← 자세한 사용법
└─ data/                 ← 원천 데이터·학습 결과·실험 기록 (Git 제외)
```

## 뭘 고치고 싶은가?

| 할 일 | 열 곳 |
| --- | --- |
| 학습 모델·하이퍼파라미터·평가 조건 변경 | `conf/base/parameters_*.yml` 또는 웹 작업실 |
| CSV 컬럼 연결·이름 변경·컬럼 추가 | 웹 편집기 또는 `conf/base/parameters_data_processing.yml` |
| 전처리 방법 추가 | `src/ml_pipeline/preprocessing/methods/` |
| 노드 함수와 작업 순서 변경 | `src/ml_pipeline/pipelines/<단계>/nodes.py`, `pipeline.py` |
| 웹 화면 동작 변경 | `src/ml_pipeline/web/`, `src/ml_pipeline/resources/` |
| 모델 기록·등록·백엔드 연결 변경 | `src/ml_pipeline/mlops/` |
| Docker 실행 환경 변경 | `Dockerfile`, `compose*.yaml`, `requirements/` |

원천 ZIP/CSV는 `data/01_raw/shop/`에 넣습니다. 실제 고객 자료·모델·개인 설정은 공유 저장소에 올리지 않습니다.
웹 실험 결과는 `data/web_experiments/<실험ID>/`에 저장됩니다. 학습 후 운영 모델 교체는 별도 승인 단계입니다.

[문서 목록](docs/README.md) · [자세한 실행 명령](docs/commands.md) · [코드 파일별 역할](src/ml_pipeline/README.md)

백엔드 전달 규격 2: [전달·교체](docs/handoff.md) · [판정 패키지](docs/core.md) · [검토의견 반영표](docs/contract-review.md).
