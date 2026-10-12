# 내 PC는 되고 다른 PC는 안 될 때

**같은 소스, 실제로 실행 중인 이미지, BGE 파일, 선택한 실험 설정을 비교한다.**
내 PC의 `data/`는 다른 PC에 자동으로 전달되지 않는다. Git pull만으로 BGE와 원천 자료를 받지 않는다.
BGE가 없으면 같은 고정 버전을 다운로드하거나 팀이 공유한 전체 모델 폴더를 사용한다.
BGE를 새로 학습하는 의미가 아니다.

## 한 번에 진단

두 PC에서 최신 소스의 `Diagnose-Workbench.cmd`를 더블클릭한다.
이미 실행 중인 컨테이너에 진단 코드를 전달하므로, 옛 이미지도 재빌드 전에 검사할 수 있다.
호스트에 Python을 설치할 필요가 없다. Docker Desktop과 실행 중인 editor/worker만 필요하다.
빌드·다운로드·학습·삭제를 실행하지 않는다.

결과는 **`data/diagnostics/workbench-날짜-시각.json`** 에 남는다.
이 파일 두 개를 비교하거나 담당자에게 전달한다. 원천 문장·환경변수 전체·인증 토큰·원본 로그를 수집하지 않는다.

공유한 모델의 실제 파일 동일성까지 확인하려면 프로젝트 PowerShell에서 아래 **한 줄**을 실행한다.

```powershell
.\Diagnose-Workbench.cmd -VerifyWeights
```

모델 전체 파일을 읽어 SHA-256을 계산한다. 큰 모델은 디스크를 읽는 시간이 들며 BGE를 GPU에 올리지는 않는다.
두 PC의 `models` 또는 `local_models` 안의 **`files_sha256`** 이 같아야 같은 가중치·토크나이저·설정 파일이다.
기본 진단은 빠른 파일 존재 검사라 `weights_verified: false`이고 실제 파일 동일성을 보장하지 않는다.

특정 실험의 선택을 검사하려면 작업실/진단표의 32자리 실험 ID로 실행한다.

```powershell
.\Diagnose-Workbench.cmd -Job 32자리실험ID -VerifyWeights
```

위 `32자리실험ID`는 실제 ID로 바꾼다. 기본 설정과 웹에서 선택한 로컬 모델은 다를 수 있으므로,
문제가 발생한 실험은 `-Job`으로 해당 실험의 설정 사본을 읽는다.

## 실패 항목 해석

| 항목 | 뜻 | 조치 |
|---|---|---|
| `ML_PIPELINE_VERSION` | 로컬 소스와 실행 이미지의 앱 버전이 다름 | 같은 최신 소스를 받은 뒤 Start-Workbench로 앱 갱신 |
| `SEMCACHE_CORE_VERSION` / `CORE_SOURCE_HASH` | 코어 버전 또는 실제 코드가 다름 | 같은 소스·이미지로 맞춤. 기존 모델 메타데이터를 임의로 변경하지 않음 |
| `CONFIGURED_MODEL_FILES` | 설정한 캐시/로컬 모델이 없거나 불완전 | 완성된 동일 모델을 공유하거나 고정 버전 다운로드를 명시 선택 |
| `OLD_NORMALIZE_VALIDATOR` | 정상 BGE를 옛 검사기가 설정 누락으로 오판 | 최신 앱으로 재빌드. `2_Normalize/config.json`을 임의로 만들지 않음 |
| `1_Pooling/config.json` 누락 | 필요한 Pooling 설정을 실제로 빠뜨림 | 모델 전체 폴더를 다시 전달 |
| `DEVICE_OPERATION` | 컨테이너 안의 GPU/CPU 계산 실패 | Docker GPU 연결과 해당 worker 종류 확인 |
| `PYTHON_313` | 다른 Python 환경의 이미지 사용 | Python 3.13용 현재 프로젝트 이미지 사용 |
| 실행 중인 editor/worker 없음 | 진단할 서비스가 없음 | SERVICE 상태 확인 후 Start-Workbench 실행 |

`models`에는 현재 설정의 모델을, `local_models`에는 등록된 로컬 모델 폴더를 표시한다.
기본 캐시는 없어도 완성된 로컬 폴더가 있다면 작업실에서 그 폴더를 명시 선택할 수 있다.
`recent_jobs`에는 ID·상태·장치·선택한 임베딩 방식만 표시한다. 원본 오류 로그는 자동 수집하지 않는다.
진단표로 원인이 안 보이면 프로젝트 PowerShell에서 아래 **한 줄**로 최근 로그를 확인한다.

```powershell
docker compose logs --tail 80 editor worker worker-cpu
```

로그는 로컬에서 확인하고 공유할 때 인증값이나 고객 정보가 있는지 확인한다.

## BGE를 공유하는 순서

1. 팀이 기준으로 쓸 BGE 모델 전체 폴더를 정한다. 기본은 `BAAI/bge-m3`, 고정 커밋 `5617a9f61b028005a4858fdac845db406aefb181`이다.
2. 모든 PC의 `ml-pipeline/data/06_models/embedding_models/bge-m3/`에 같은 폴더 내용을 넣는다.
3. 작업실 **내 모델 폴더 사용 → bge-m3** 선택.
4. `-VerifyWeights` 진단으로 두 PC의 `files_sha256`을 비교한다.
5. 임베딩 조건과 학습 설정·데이터·seed도 맞춰 학습한다.

파일 구조는 다음과 같다. `.bin`만 공유하지 않는다.

```text
embedding_models/bge-m3/
├─ config.json
├─ tokenizer_config.json
├─ tokenizer.json / sentencepiece.bpe.model
├─ pytorch_model.bin 또는 model.safetensors
├─ modules.json
├─ sentence_bert_config.json 등 원래 설정 파일
└─ 1_Pooling/config.json
```

`Normalize`는 저장할 설정이 없는 모듈이라 `2_Normalize` 폴더가 없어도 정상이다.
Hugging Face 캐시의 snapshots에는 blobs를 가리키는 링크가 있을 수 있다.
공유할 때는 링크 대상의 **실제 파일 내용**을 복사한다. snapshots 링크만 보내면 상대 PC에서는 끊어질 수 있다.
모델 파일은 소스 ZIP·Git에 포함되지 않는다. 전체 모델 폴더는 별도로 전달한다.
로컬 모델 학습에는 파일 지문을 기록하며, 운영 전달은 기존 코어·공식 검증 조건을 따른다.

같은 BGE는 필요한 조건이다. 결과까지 비교하려면 `embedding`의 pooling·prefix·길이·장치,
`training_conditions`의 표본·seed·학습 설정과 라이브러리 버전도 확인한다.
GPU 종류·자료형·연산 차이 때문에 소수점 단위까지 완전히 같은 결과를 항상 보장하지는 않는다.
