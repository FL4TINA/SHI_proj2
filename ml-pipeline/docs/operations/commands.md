# 실행 명령 모음

아래 명령은 `ml-pipeline/` 폴더 기준입니다. **한 줄씩 실행합니다.** Docker Desktop은 Windows 호스트에서 실행하며 Linux 컨테이너 안에 Docker를 다시 설치하는 작업이 아닙니다.

## Windows: 최초 준비와 평소 시작

PowerShell:

```powershell
cd D:\SHI_PJT2\ml-pipeline
# 최초 준비 또는 설치 환경 변경에만 실행. 필요한 장치 하나를 선택합니다.
.\Build-CPU.bat
# GPU를 사용할 때는 위 CPU 준비 대신:
.\Build-CUDA.bat
```

평소 시작은 필요한 한 줄만 실행합니다:

```powershell
& ".\Start-Workbench.cmd"
# GPU 실행:
& ".\Start-Workbench.cmd" -Gpu
# 앱 코드 변경이 없을 때만 빌드 생략:
& ".\Start-Workbench.cmd" -Gpu -SkipBuild
```

Start는 설치 환경을 검사하고 앱 코드만 빌드합니다. 환경이 없거나 다르면 멈추며 패키지를 자동 설치하지 않습니다. 현재 환경 재사용·기존 GPU 앱에서 환경 가져오기는 [설치 환경 설명](runtime-images.md)을 따릅니다. `Start-Workbench-CPU.cmd`는 CPU용 호환 실행 버튼입니다.

Linux/macOS(호스트 python3 필요):

```bash
python3 scripts/build-runtime.py --cpu   # 최초 CPU 환경 명시적 준비
bash scripts/start-workbench.sh          # 평소 CPU 실행
# GPU를 선택할 때:
python3 scripts/build-runtime.py
bash scripts/start-workbench.sh --gpu
```

## 웹 주소와 작업 순서

| 기본 주소 | 역할 |
| --- | --- |
| `http://localhost:8081/editor/workbench` | 왼쪽 ①자료 → ②전처리 → ③모델 → ④학습 → ⑤결과 |
| `http://localhost:8081/editor` | 전처리 규칙·컬럼 편집 |
| `http://localhost:8081/editor/eda` | 분포·결측치·통계·모델 보고서 |
| `http://localhost:8080` | Kedro 흐름도 |
| `http://localhost:5000` | MLflow 실험·모델 기록 |
| `http://localhost:8082/docs` | 별도로 켠 판정 API의 요청 문서 |

Windows 시작 도구가 포트 충돌을 피하면 실제 주소는 실행 마지막 안내를 따릅니다. Chrome/Edge에서 엽니다. 단계 전환과 상태 조회는 학습을 실행하거나 선택한 설정을 바꾸지 않습니다. [작업실 사용법](../guides/workbench.md).

## 데이터 위치와 직접 실행

원천 ZIP/CSV는 `data/01_raw/shop/`, 완성 QA는 `data/01_raw/prepared/shop_qa.parquet` 또는 웹 업로드입니다. 원천에는 QA번호/QA여부 등 필수 컬럼이 필요합니다. [전처리 입력](../reference/preprocessing.md), [완성 QA 규격](../guides/prepared-data.md).

아래는 환경과 앱 이미지가 준비된 상태의 명령입니다. 기본 Compose의 로컬 이미지를 사용하며 빌드·pull을 자동 실행하지 않습니다.

```bash
# CPU: 원천 전처리만
docker compose run --rm --no-build --pull never ml-pipeline-cpu kedro run --pipelines data_processing
# GPU: 저장한 전처리 결과로 모델 단계
docker compose run --rm --no-build --pull never ml-pipeline kedro run --pipelines model_training --params embedding.device=cuda
# 저장한 후보로 비교·통계·보고서
docker compose run --rm --no-build --pull never ml-pipeline-cpu kedro run --pipelines research
# 원천부터 기본 전체 흐름(CPU)
docker compose run --rm --no-build --pull never ml-pipeline-cpu
```

CLI는 catalog의 같은 출력 경로를 갱신합니다. 전처리 A/B 비교와 개별 설정 보존은 웹의 실행별 폴더를 사용합니다. 전처리 결과는 `data/web_runs/<전처리ID>/`, 학습 결과는 `data/web_experiments/<실험ID>/`에 저장합니다.

## 상태 확인·GPU 확인

```bash
docker compose ps -a
docker compose logs --tail 80 mlflow viz editor worker worker-cpu
docker compose run --rm --no-build --pull never ml-pipeline python -c "import torch; print(torch.cuda.is_available()); assert torch.cuda.is_available(); print(torch.cuda.get_device_name(0))"
```

다른 PC에서만 실패하면 `Diagnose-Workbench.cmd`로 환경·BGE·장치를 확인합니다. [진단 방법](../guides/debugging.md).

## 기존 결과 등록·시험 API

설치 환경과 저장된 결과가 준비된 뒤:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File ".\scripts\Deploy-MLOps.ps1" -Cpu -ImportExisting
# GPU 작업실 + 기존 결과 등록 + candidate 시험 API:
powershell -NoProfile -ExecutionPolicy Bypass -File ".\scripts\Deploy-MLOps.ps1" -Gpu -Workbench -ImportExisting -Preview
```

등록은 재학습과 운영 승격을 하지 않습니다. Preview는 candidate용이며 champion을 바꾸지 않습니다. 승인 모델·공식 10건·품질 조건·별칭 교체는 [MLOps](mlops.md), [백엔드 전달](../contracts/handoff.md)을 따릅니다. 보고서의 과거 수치를 현재 모델 성능으로 사용하지 않습니다.

## 배포와 패키지 만들기

```bash
python scripts/package_release.py
python scripts/package_core.py
```

최신 소스 ZIP과 core wheel은 `dist/`에 생성됩니다. 실제 고객 자료·BGE 가중치·모델·.env·conf/local·캐시는 포함하지 않습니다. 공개 이미지 빌드·배포는 [배포 방법](deployment.md), 이미지별 역할은 [Docker 설명](docker-images.md)을 참고합니다.
