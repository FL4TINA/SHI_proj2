# 임베딩 모델이 없을 때

파이프라인 0.9.9 · 공유 코어 0.3.3.

`Start-Workbench.cmd` 실행 → 브라우저 작업실 → **전체 학습**.
기본 모델이 이미 있으면 인터넷 없이 재사용한다. 없거나 불완전하면 학습 시작 시 Hugging Face에서 고정 버전을 자동 다운로드한다. 화면 접속만으로 다운로드하지는 않는다.

| 선택 | 하는 일 | 저장 위치 |
|---|---|---|
| 기존 기본 모델 재사용 | 설정된 고정 커밋의 완성된 캐시를 오프라인으로 사용 | `data/06_models/huggingface/` |
| 내 모델 폴더 사용 | 사용자가 넣은 완성된 SentenceTransformer 폴더 사용 | `data/06_models/embedding_models/<폴더명>/` |
| 기본 BGE 자동 준비 | 학습 시작 후 모델이 없으면 pretrained BGE 다운로드, 있으면 재사용 | `data/06_models/huggingface/` |

**새로 받기 = pretrained BGE 다운로드. BGE를 처음부터 학습하는 기능은 아니다.**
일부 파일만 받은 캐시는 준비된 모델로 보지 않는다. 기본 설정은 다운로드를 허용한다. 인터넷을 막으려면 `source_mode: cache_only`를 지정한다. 선택한 로컬 모델에 오류가 있으면 다른 BGE로 대체하지 않고 오류를 표시한다.
현재 공유 코어는 `sentence_transformers.models.Normalize`에 별도 설정 파일이 필요 없음을 반영한다. 정상 BGE 캐시의 `2_Normalize/config.json`이 없다는 이유로 재다운로드를 요구하지 않는다. Pooling 설정·가중치·토크나이저 누락 검사는 유지한다.
여러 모델 빠른 비교는 저장된 후보/벡터를 쓰므로 임베딩 모델 선택이나 재다운로드가 필요 없다.

## 내 폴더 넣는 순서

1. Windows 프로젝트가 `D:\SHI_PJT2\ml-pipeline`이면 `D:\SHI_PJT2\ml-pipeline\data\06_models\embedding_models\bge-local\`에 모델 **전체 폴더 내용**을 넣는다.
2. `config.json`, `tokenizer_config.json`, tokenizer 파일, `model.safetensors` 또는 `pytorch_model.bin`이 필요하다. 분할 가중치는 index와 모든 shard가 필요하다. SentenceTransformer 저장 폴더의 `modules.json`과 모듈 하위 폴더도 함께 복사한다. 폴더명은 영문/숫자/밑줄/하이픈을 쓴다.
3. 작업실의 **모델 폴더 목록 새로고침** → **내 모델 폴더 사용** → `bge-local` 선택 → 학습 시작.

폴더가 불완전하면 누락 파일을 화면에 표시한다. 목록 확인은 가중치를 다운로드하거나 RAM에 올리지 않는다.
학습 전에 실행기가 파일 지문을 계산한다. 다른 가중치로 바뀌면 이전 벡터를 섞어 쓰지 않는다.
실제 로딩 시에도 모델 형식과 pooling을 검사한다. 파일이 존재한다는 검사만으로 모든 모델의 호환성을 보장하지 않는다.
현재 BGE의 CLS pooling/길이/접두사 설정과 다른 모델을 실험하려면 YAML의 임베딩 조건도 맞춰야 한다.

## 파일 세 종류 구분

- **임베딩 모델 가중치**: 문장을 숫자로 바꾸는 도구. 위 두 모델 폴더에 보관한다.
- **`.npy` 임베딩 결과**: 도구로 만든 문장 벡터. `embedding.cache_dir` 및 `cache_vectors` 출력에 보관한다.
- **LightGBM 등 판단 모델**: 답변 재사용 여부를 배우는 모델. 실험별 `06_models`와 전달 번들에 보관한다.

가중치는 Git/source ZIP/독립 wheel에 포함하지 않는다. Docker CUDA/PyTorch 실행 환경 캐시와도 별도다.
소스 업데이트 때문에 `Build-CUDA.bat`를 다시 돌릴 필요는 없다.

## 웹 없이 실행

기본은 `conf/base/parameters_model.yml`의 `embedding.source_mode: download`이다.
이 설정도 완성된 캐시가 있으면 인터넷에 연결하지 않는다. 누락 시에만 다운로드한다.

```bash
# 다운로드 허용: 기본 모델/고정 커밋을 그대로 받는다.
kedro run --pipelines model_training --params="embedding.source_mode=download"

# 전체 모델 폴더 사용: /app/data는 Docker 안의 프로젝트 data이다.
kedro run --pipelines model_training --params="embedding.source_mode=local,embedding.local_model_dir=/app/data/06_models/embedding_models/bge-local"
```

웹 선택은 실험의 request/설정 사본에 보관하며 기본 YAML을 덮어쓰지 않는다.
실행기는 전처리/학습 전에 모델 파일을 준비한다. 다운로드 오류는 해당 실험을 실패로 남긴다.

## 백엔드 전달

로컬 모델은 `local/<이름>`과 가중치 SHA-256을 기록한다. 기본 BGE의 Hugging Face 커밋과 같다고 처리하지 않는다.
따라서 현재 계약의 **고정 HF 커밋 확인** 운영 승인 조건을 자동 통과시키지 않는다. 실험/전달 초안으로 쓸 수 있다.
서비스도 동일한 완성 폴더를 준비하고 `SERVING_EMBEDDING_PATH`를 지정해야 한다. 내용 지문이 다르면 중단한다.
기본 BGE 서비스도 동일 커밋 캐시를 재사용하고 없으면 자동 준비한다. 오프라인 운영에는 `SERVING_EMBEDDING_SOURCE=cache_only`를 지정하고 모델을 미리 넣는다.

로컬 폴더/오프라인 인자는 [SentenceTransformer 공식 API](https://www.sbert.net/docs/package_reference/sentence_transformer/model.html)에,
모델 캐시 다운로드는 [Hugging Face 공식 API](https://huggingface.co/docs/huggingface_hub/main/en/package_reference/file_download)에 따른다.

팀이 같은 BGE를 공유하려면 **전체 폴더**를 각자의 자료함에 넣고 파일 SHA-256을 비교한다. [공유 순서와 PC별 진단](../guides/debugging.md).

## 실제 BGE 저장 위치

`data/06_models/huggingface/models--BAAI--bge-m3/snapshots/5617a9f61b028005a4858fdac845db406aefb181/`

같은 고정 커밋을 받으므로 다른 PC에서도 같은 가중치를 사용한다. 기본 dense 임베딩용 파일만 받으며 ONNX·별도 ColBERT 가중치는 제외한다. 다운로드 중에는 로그에 진행률이 나오고, 실패하면 실험이 실패로 표시된다. 빈 `models--BAAI--bge-m3` 폴더만으로는 준비 완료로 처리하지 않는다.

## 내 모델 선택과 실제 경로

기본 Windows 프로젝트가 `D:\SHI_PJT2\ml-pipeline`이면 모델 자료함은
`D:\SHI_PJT2\ml-pipeline\data\06_models\embedding_models`입니다.
자료함 아래 `bge-local` 같은 하위 폴더에 전체 모델을 넣습니다. Docker 안에서는 `/app/data/06_models/embedding_models/bge-local`로 보입니다.

`models--BAAI--bge-m3` 같은 Hugging Face 캐시 폴더도 `blobs`·`refs`·`snapshots`를 포함해 통째로 넣을 수 있습니다. `refs/main`이 가리키는 모델을 사용하며, 그 기록이 없으면 snapshot이 하나일 때만 선택합니다. 여러 버전이 있고 사용할 버전을 알 수 없으면 선택을 막고 이유를 표시합니다. 심볼릭 링크의 가중치를 공유할 때 `blobs`를 빼면 모델이 완성되지 않습니다.

화면에서 **모델 폴더 목록 새로고침 → 내 모델 폴더 사용 → 등록된 모델 폴더 선택** 순서로 사용합니다. 모델 자료함이 비면 선택할 모델이 없다는 설명과 경로가 표시됩니다. 이미 받은 기본 BGE는 **기존 기본 모델 재사용**으로도 사용할 수 있습니다.
