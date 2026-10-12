# 설치 환경과 앱 코드를 따로 보관하기

**Start는 기존 설치 환경 검사와 앱 코드 빌드·서버 시작만 합니다. 자동 설치·가져오기·다운로드는 실행하지 않습니다.**

최초 준비·CPU 환경 변경: `Build-CPU.bat`. GPU 환경 준비·변경: `Build-CUDA.bat`. GPU 앱 실행: `Start-Workbench.cmd -Gpu`.

```text
docker/Dockerfile.runtime
    ├─ 웹 패키지 환경 ───────────┐
    └─ CPU 또는 CUDA·PyTorch·학습 환경 ──┤ 한 번 준비하고 보관
                               ↓
Dockerfile                     코드만 얹기
                               ↓
Start-Workbench.cmd            MLflow·Viz·작업실·학습 실행기 시작
```

## 언제 무엇을 누르나

| 바뀐 것 | 실행 |
| --- | --- |
| Python 코드, 웹 화면, 노드, 기본 설정 | `Start-Workbench.cmd` |
| CPU PyTorch, `requirements/*lock.txt`, 환경 Dockerfile | `Build-CPU.bat` → `Start-Workbench.cmd` |
| GPU CUDA wheel·PyTorch·설치 목록 | `Build-CUDA.bat` → `Start-Workbench.cmd -Gpu` |
| CPU 설치 환경 | `Build-CPU.bat` → `Start-Workbench.cmd` |

원천 데이터·모델·MLflow 기록은 기존 `data/`에 그대로 남습니다.
BAT는 컨테이너를 지우거나 Docker 저장소를 초기화하지 않습니다.
환경 BAT는 **설치 환경만** 준비합니다. 앱과 서버 반영은 Start가 담당합니다.

## 처음 분리할 때

기존 `shi-ml-pipeline:0.8.1-gpu` 이미지가 있으면 Python 3.13, 설치 목록 해시,
setuptools 81.0.0, Torch 버전과 CPU/CUDA wheel 종류를 검사합니다.
설치 목록에 있는 패키지들의 실제 버전도 모두 확인합니다.
조건이 맞으면 `ENV IMPORT`로 이미 설치된 환경을 가져옵니다. GPU 패키지를 다시 내려받지 않습니다.
기존 이미지가 없거나 다르면 `ENV BUILD`로 최초 설치합니다. 이때 다운로드가 필요합니다.

이후 정상 실행에는 `ENV REUSED`가 나옵니다. 환경 이미지가 있으나 규격이 바뀌면
Start는 `-CheckOnly`로 검사합니다. 환경이 없거나 규격이 바뀌면 환경 BAT 실행을 안내하고 멈춥니다. `-SkipBuild`도 이 검사를 거치며 자동 설치하지 않습니다.
설치 환경 이미지를 수동으로 삭제하면 다음 실행에서 다시 준비해야 합니다.

## 시작 창이 멈춰 보이면

Start를 누르면 즉시 `[1/6] Starting PowerShell...`과 프로젝트 위치가 표시됩니다.
이후 Docker 확인 → Compose/포트 확인 → 코드 빌드 → 장치 확인 → 서버 시작 단계가 표시됩니다.
Docker Desktop이 응답하지 않으면 기본 30초 뒤 안내하고 빌드 전에 멈춥니다.
Docker Desktop에서 엔진이 실행 중인지 확인한 뒤 Start를 다시 실행합니다.
계속 멈추면 마지막으로 표시된 단계와 오류 문구를 확인합니다.

로컬 앱 이미지 태그는 `shi-ml-pipeline:cpu`, `:gpu`, `:viz`, `:mlflow`로 고정합니다. Python의 앱 버전과 배포 릴리스 버전은 별도로 기록합니다. 기존 `.env`에서 이미지 이름을 직접 지정했다면 그 지정은 유지됩니다.

이미지 이름은 `.env`의 `WEB_RUNTIME_IMAGE`, `GPU_RUNTIME_IMAGE`, `CPU_RUNTIME_IMAGE`로 지정합니다.
앱 이미지 이름과 별개입니다. 앱 코드 버전이 바뀌어도 환경 이미지는 재사용합니다.
태그 이름보다 검증한 해시·Torch 설정이 환경 일치 여부를 결정합니다.

## CUDA/PyTorch를 바꾸려면

`.env`의 `TORCH_VERSION`, `TORCH_INDEX_URL`을 지원되는 조합으로 바꾸고 환경 BAT를 실행합니다.
전체 학습 lock 파일의 Torch 버전도 일치해야 합니다. CUDA wheel은 컨테이너 라이브러리이며,
Windows NVIDIA 드라이버의 별도 업데이트가 필요한 경우에는 사용자가 관리합니다.

`Build-CUDA.bat -Fresh`는 기존 앱 이미지에서 환경을 가져오지 않고 환경 Dockerfile로 만듭니다.
Docker 캐시는 그대로 사용합니다. 변경 없는 CUDA 설치 층은 캐시에 있으면 다시 쓰고,
학습 패키지 목록만 바뀌면 기존 환경을 바탕으로 `training-update` 경로에서 나머지 패키지만 갱신합니다.
이 경로에서는 CUDA·PyTorch 설치 명령을 실행하지 않습니다. 환경 Dockerfile 자체나
CUDA·Torch 설정이 바뀌면 전체 환경 빌드 경로를 사용하며, 사용 가능한 Docker 캐시는 유지합니다.

## 직접 Compose를 쓰는 경우

처음에는 환경 준비 명령을 먼저 실행합니다. 이후에는 일반 Compose 빌드로 코드만 갱신합니다.

```powershell
Build-CPU.bat
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\Build-Runtime.ps1 -CheckOnly -Cpu
docker compose build mlflow viz editor ml-pipeline-cpu
```

웹 환경만 갱신하려면 `Build-CUDA.bat -WebOnly`.
Linux/macOS에서는 호스트 `python3`(표준 라이브러리만 사용)가 필요합니다.

```bash
python3 scripts/build-runtime.py --check-only --cpu # 기존 환경 검사만, 없으면 종료
python3 scripts/build-runtime.py                   # GPU+웹 환경 명시적 갱신
python3 scripts/build-runtime.py --cpu             # CPU+웹 환경 갱신
bash scripts/start-workbench.sh --gpu              # GPU 앱·서버 실행
bash scripts/start-workbench.sh                    # 기본 CPU 앱·서버 실행
```

Publish 도구와 CI도 환경 준비 후 앱을 빌드합니다. `compose.release.yaml` 사용자는
이미 완성된 공개 이미지를 내려받으므로 별도 환경 이미지 빌드가 필요 없습니다.

## 확인 범위

검사에서는 Docker 호출을 흉내 내어 최초 설치, 기존 GPU 환경 가져오기, 재실행 시 설치 생략,
환경 변경 감지, CPU/GPU 분리, 실패 전달을 확인합니다.
실제 Windows Docker 빌드·GPU 실행은 사용자 PC에서 확인해야 합니다.

## 차단 확인

앱 태그·버전만 바뀐 경우 설치 환경 검사에서 `ENV REUSED`가 출력되고 CUDA 설치 명령은 실행되지 않습니다. 환경이 없으면 `Environment missing`, CUDA·설치 목록이 다르면 `Environment changed`로 종료합니다. 설치를 원할 때만 환경 BAT를 직접 실행합니다. 코드 빌드의 `pip install --no-index --no-deps`는 앱 코드 등록이며 외부 패키지를 설치하지 않습니다.

## 환경 태그가 없지만 기존 GPU 앱 이미지가 있을 때

이미지 목록에 버전 태그의 GPU 앱은 있으나 `shi-ml-runtime:*`이 없다면, 기존 앱의 설치 환경을 재사용할 수 있습니다. 아래 준비 명령은 **재사용만 허용**합니다. Python 3.13·설치 목록·패키지 버전·Torch wheel을 검사하고 맞으면 `Dockerfile.runtime-import`로 환경 태그를 만듭니다. 설치 명령을 실행하지 않습니다. 맞지 않거나 이미지가 없으면 멈추며 자동 설치로 넘어가지 않습니다.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File "D:\SHI_PJT2\ml-pipeline\scripts\Build-Runtime.ps1" -TrainingSourceImage "shi-ml-pipeline:0.9.1-gpu" -ReuseOnly
& "D:\SHI_PJT2\ml-pipeline\Start-Workbench.cmd" -Gpu
```

GPU 원본 태그는 각 PC의 실제 이미지 이름으로 지정합니다. 웹 원본은 Compose의 Viz 이미지이며, 별도 지정은 `-WebSourceImage`를 사용합니다. 기존 앱 이미지와 데이터는 보존합니다. 이미 일치하는 환경은 준비 도구를 직접 실행해도 빌드를 건너뜁니다.
웹 환경만 없으면 `Build-CUDA.bat -WebOnly`로 웹 부분만 준비할 수 있습니다. 이 옵션은 GPU·CPU 학습 환경을 건드리지 않습니다.
Linux/macOS 대응 명령은 `python3 scripts/build-runtime.py --training-source-image shi-ml-pipeline:0.9.1-gpu --reuse-only`입니다.
