# 코드 구조와 수정 위치

**설정은 `conf/`, 작업 순서는 `pipelines/`, 모델 계산은 `modeling/`, 실행 관리는 `jobs/`, 웹은 `web/`, 운영 연결은 `mlops/`.**

```text
src/ml_pipeline/
├─ pipelines/                 # Kedro 입력 → 작업 함수 → 출력 연결
├─ modeling/
│  ├─ settings.py             # 모델별 파라미터 규격·기본값
│  ├─ selection.py            # 단일 모델·앙상블·캐스케이드 후보 구조
│  ├─ composites.py           # 실제 평균·투표·순차 판정
│  ├─ thresholds.py           # val 점수로 채택선 계산
│  └─ sweep.py                # 변화 항목·시작·끝·간격 검사
├─ jobs/
│  ├─ training.py             # 학습 큐 가져오기·실행·중지·복구
│  ├─ preprocessing.py        # 전처리 프로세스 실행·종료 상태 기록
│  ├─ states.py               # 대기·실행 상태와 실행기 기능 목록
│  └─ storage.py              # 완성된 파일로 교체·ID 검사·UTC 시각
├─ web/
│  ├─ editor.py               # 전처리 설정·미리보기·실행 관리
│  ├─ workbench.py            # 자료·실험 조건·예약·결과 관리
│  ├─ eda.py                  # 통계·보고서 서비스
│  ├─ routes/                 # editor·workbench·eda HTTP 주소
│  └─ assets.py               # 웹 파일 이름 → 실제 화면별 위치
├─ resources/
│  ├─ editor/                 # 전처리 화면·규칙 입력
│  ├─ workbench/              # 왼쪽 5단계·모델 선택·학습·범위 그래프
│  ├─ eda/                    # 통계 화면
│  ├─ viz/                    # Kedro 영역 표시
│  └─ *.json / *.csv          # 처음 설치할 기본 전처리 규칙
├─ preprocessing/             # 실제 짝짓기·문장/컬럼 처리
└─ mlops/                     # 실험 기록·모델 등록·전달·교체
```

## 프로젝트 루트

```text
ml-pipeline/
├─ README.md / ARCHITECTURE.md     # 입구와 전체 구조
├─ Start-Workbench*.cmd           # 평소 시작(CPU 기본 / -Gpu 선택)
├─ Build-CPU.bat / Build-CUDA.bat  # 최초 또는 설치 환경 변경 때만
├─ Diagnose-Workbench.cmd         # 다른 PC 환경 진단
├─ Dockerfile / compose*.yaml     # 앱 코드·서비스 실행
├─ docker/                       # 큰 설치 환경과 컨테이너 시작 도구
├─ conf/base/                    # 공통 설정
├─ conf/local/                   # 내 PC 설정(Git 제외)
├─ src/                          # 계산·웹·운영·공유 코어
├─ tests/                        # 기능 검사, ui/는 JS 화면 검사
├─ scripts/                      # 시작·환경 준비·배포·자료 등록·패키징
├─ requirements/                 # 고정 설치 목록
├─ docs/                         # 목적별 설명서
├─ dist/                         # 최신 소스 ZIP + 공유 코어 wheel(Git 제외)
└─ data/                         # 실제 데이터·모델·실험·기록(Git 제외)
```

[문서 목록](../README.md)의 `guides/`, `models/`, `operations/`, `reference/`, `contracts/`, `history/`에서 목적별로 찾습니다. 전달 양식은 `docs/templates/`, 검수 기록은 `docs/audits/`입니다. 루트의 `ARCHITECTURE.md`가 현재 아키텍처 문서이며 옛 `Pipeline_ARCHITECTURE.md`는 중복 문서라 제거했습니다.

## 2026-10-12 정리

- 과거 소스 ZIP/core wheel과 Python 캐시·생성 메타데이터를 제거하고 `dist/`에 현재 0.9.9 ZIP과 0.3.3 wheel을 남깁니다.
- MD를 목적별 폴더로 모으고 모든 상대 링크를 새 경로로 연결했습니다. 과거 검토 문서는 이력으로 표시합니다.
- Start의 CPU 기본 동작·장치 auto·설치 차단·환경 재사용·완성 QA 입력·사이드바·교정표 충돌 안내를 현재 코드에 맞췄습니다.
- `.env`, `conf/local/`, `data/`, `.viz/`는 보존합니다. 실제 데이터와 실험 기록은 소스 정리 대상이 아닙니다.
- Python 모듈의 실제 계산 구조는 유지합니다. CUDA·패키지 lock·앱 버전·학습 규칙을 바꾸지 않습니다.

## 기존 이름의 작은 파일은 왜 남겼나?

루트의 `model_settings.py`, `model_selection.py`, `composite_models.py`, `threshold_selection.py`, `parameter_sweep.py`는 새 실제 모듈로 연결하는 파일이다. `experiment_worker.py`, `editor_job.py`는 기존 `python -m` 실행 명령을 새 실행기에 연결한다.

예전 모델의 pickle에는 `ml_pipeline.composite_models.SoftVotingClassifier` 같은 경로가 저장될 수 있다. 이 연결 파일을 삭제하면 기존 모델·외부 코드·Docker 명령이 끊길 수 있다. 기능을 고칠 때는 새 실제 폴더를 수정하고 연결 파일에 계산 코드를 추가하지 않는다.

실제 데이터·임베딩 가중치·학습 결과·개인 설정은 이번 코드 정리 대상에서 제외한다. `Start-Workbench.cmd`로 앱 코드를 갱신한 뒤 기존 웹 주소와 같은 방식으로 사용한다.
