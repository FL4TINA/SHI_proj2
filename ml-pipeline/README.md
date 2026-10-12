> **2026-10-08 최신 규격:** QA번호 짝짓기·11개 특징·MD5 고정 표본 적용. 완성 Parquet는 작업실에서 바로 사용한다. [변경과 실행 방법](docs/history/preprocessing-20261008.md).

# SHI ML Pipeline

**① 자료 넣기 → ② 전처리·저장 → ③ 모델 선택 → ④ 모델 학습 → ⑤ 결과 비교.**
Kedro는 작업 순서를 연결하고, MLflow는 실험 조건·결과·모델 버전을 기록합니다.

전체 그림과 단계별 역할: **[파이프라인 아키텍처](ARCHITECTURE.md)**.

## 실행

Docker Desktop을 켜고 아래 파일을 더블클릭합니다.

- 기본 CPU 실행: **`Start-Workbench.cmd`**
- GPU 실행: **`Build-CUDA.bat`**로 환경 준비 후 `Start-Workbench.cmd -Gpu`

**Start는 설치·다운로드를 자동 실행하지 않습니다.** 처음 설치하거나 환경이 없으면 `Build-CPU.bat`(GPU는 `Build-CUDA.bat`)를 직접 실행합니다. 환경이 없거나 설치 목록이 다르면 Start는 안내하고 멈춥니다.
그다음부터 `Start-Workbench.cmd`는 **설치 환경 재사용 → 코드 빌드 → 웹 실행**만 합니다.
앱 이미지의 로컬 태그는 `cpu`·`gpu`·`viz`·`mlflow`로 고정합니다. 앱 버전 변경으로 CUDA 환경을 새로 만들지 않습니다.
CPU 설치 환경을 준비하거나 변경할 때는 **`Build-CPU.bat`**를 실행합니다. CUDA 환경은 GPU 실행을 선택할 때만 **`Build-CUDA.bat`**로 준비합니다.
BGE 모델과 CPU PyTorch는 유지합니다. 새 문의를 임베딩하려면 필요합니다. [이미지별 역할·CPU 사용법](docs/operations/docker-images.md).
[설치 환경 분리 설명](docs/operations/runtime-images.md). 준비가 끝나면 웹 작업실이 열립니다.
왼쪽 사이드바의 다섯 단계를 고르면 오른쪽에 그 단계만 표시됩니다. 입력값·학습은 유지되고 상태 갱신 때 화면을 자동 이동하지 않습니다. 원천 CSV/ZIP은 ②에서 전처리하고, 저장한 QA Parquet를 ③·④의 입력으로 사용합니다. ②에서 저장 위치와 **Parquet 내려받기**를 확인할 수 있습니다.
전처리 결과는 `data/web_runs/<전처리ID>/03_primary/shop_qa_clean.parquet`에 남습니다. **이 파일이 있으면 이후 학습에 원천 자료는 필요 없습니다.**
전처리한 `.parquet`도 **새 자료 올리기 → 전처리 완료 · QA Parquet**로 등록합니다. 검수 후 전처리를 건너뛰고 학습합니다. [파일 규격·A/B 비교·수정 요약](docs/guides/prepared-data.md).
앙상블은 확률 평균·투표와 가중치를, 캐스케이드는 2~4단계 모델 순서·넘김 조건·경계를 직접 정합니다. RF→XGBoost 같은 구조를 그림으로 확인하고 실행합니다. 필요한 부품은 자동 포함됩니다. [구조와 체크 사용법](docs/models/model-comparison.md).
파라미터를 점차 늘려 비교할 때는 **파라미터 변화 비교**에서 모델을 체크하고 시작·끝·간격을 정합니다. 기존 후보로 모든 값을 학습하고 성능 그래프·CSV를 남깁니다. [사용법](docs/models/parameter-sweep.md).
Windows Chrome/Edge에서 열고, 접속 주소는 시작 도구가 안내합니다.
다른 PC에서 실패하면 **`Diagnose-Workbench.cmd`**로 이미지·BGE·장치를 검사합니다. [진단표 비교·BGE 공유 방법](docs/guides/debugging.md).

Linux/macOS 기본 CPU 실행: `bash scripts/start-workbench.sh`. GPU는 `--gpu`를 붙입니다.

## 폴더 지도

```text
ml-pipeline/
├─ Start-Workbench*.cmd   ← Windows 실행 버튼
├─ Build-*.bat           ← 설치 환경 변경할 때만 실행
├─ Dockerfile            ← 앱 코드만 빌드
├─ compose*.yaml         ← 웹·학습·MLflow 함께 실행
├─ conf/                 ← 설정 바꾸는 곳
│  ├─ base/              ← 공통 기본값
│  └─ local/             ← 내 PC 설정 (Git 제외)
├─ src/ml_pipeline/      ← 실제 Python 코드
│  ├─ modeling/          ← 모델 조건·결합 구조·채택선·스윕 공통 도구
│  ├─ jobs/              ← 학습·전처리 실행기·상태·파일 저장
│  ├─ pipelines/         ← 전처리·캐시·학습·평가·분석의 nodes.py / pipeline.py
│  ├─ preprocessing/     ← 컬럼 규칙과 교체할 전처리 방법
│  ├─ web/               ← 컬럼 편집기·EDA·작업실 서비스와 routes/ API
│  ├─ mlops/             ← MLflow 기록·모델 등록·백엔드 전달·모니터링
│  └─ resources/         ← editor/·workbench/·eda/·viz/ 화면 + 기본 규칙
├─ src/semcache_core/     ← 백엔드와 공유할 전처리·특징·판정 패키지
├─ requirements/         ← Python 패키지 설치 목록
├─ scripts/              ← 실행·배포·소스 ZIP 만들기
├─ docker/               ← 설치 환경 Dockerfile·컨테이너 시작 스크립트
├─ tests/                ← 기능 검사, ui/에 화면 JS 검사
├─ docs/                 ← guides/·models/·operations/·reference/·contracts/·history/ 설명서
└─ data/                 ← 원천 데이터·학습 결과·실험 기록 (Git 제외)
```

## 뭘 고치고 싶은가?

| 할 일 | 열 곳 |
| --- | --- |
| 학습 모델·하이퍼파라미터·평가 조건 변경 | `conf/base/parameters_*.yml` 또는 웹 작업실 |
| 모델마다 다른 학습 조건 변경 | 웹의 모델별 탭 또는 `parameters_comparison_<모델>.yml` ([설명](docs/models/model-settings.md)) |
| CSV 컬럼 연결·이름 변경·컬럼 추가 | 웹 편집기 또는 `conf/base/parameters_data_processing.yml` |
| 전처리 방법 추가 | `src/ml_pipeline/preprocessing/methods/` |
| 노드 함수와 작업 순서 변경 | `src/ml_pipeline/pipelines/<단계>/nodes.py`, `pipeline.py` |
| 웹 화면 동작 변경 | `src/ml_pipeline/web/`, `src/ml_pipeline/resources/` |
| 모델 기록·등록·백엔드 연결 변경 | `src/ml_pipeline/mlops/` |
| Docker 실행 환경 변경 | `Dockerfile`, `compose*.yaml`, `requirements/` |

원천 ZIP/CSV는 `data/01_raw/shop/`에 넣습니다. 실제 고객 자료·모델·개인 설정은 공유 저장소에 올리지 않습니다.
웹 실험 결과는 `data/web_experiments/<실험ID>/`에 저장됩니다. 학습 후 운영 모델 교체는 별도 승인 단계입니다.

[제품 아키텍처와 연결 검토](docs/history/architecture-review.md) · [문서 목록](docs/README.md) · [자세한 실행 명령](docs/operations/commands.md) · [코드 파일별 역할](src/ml_pipeline/README.md)

백엔드 전달 규격 2: [전달·교체](docs/contracts/handoff.md) · [판정 패키지](docs/reference/core.md) · [검토의견 반영표](docs/contracts/contract-review.md).

기본 BGE가 없거나 불완전하면 학습 시작 시 **Hugging Face에서 고정 버전을 자동 다운로드**한다. 완성된 모델은 재사용한다. **내 모델 폴더 사용**도 가능하다. [모델 폴더 넣는 법](docs/models/embedding-models.md).

사용자 전처리 규칙은 [규칙 편집·A/B 비교 안내](docs/guides/preprocessing-rules.md)를 참고하세요. 짝짓기·문장 정리·답변 틀·중복·의도 통합을 화면에서 고르고, 규칙을 저장하여 같은 실행 코드로 미리보기·전체 처리를 합니다.

파일별 수정 위치와 정리 내역은 [코드 구조 안내](docs/reference/code-layout.md)를 참고하세요.
