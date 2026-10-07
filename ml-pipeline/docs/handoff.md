# 백엔드 규격 오기 전에 준비한 것

지금은 **파일 포장과 검증 도구까지 준비**했다. 실제 채팅 백엔드와 연결됐다는 뜻은 아니다.
상대의 판정 함수 규격·관리자 API 요청/응답·검증 10건이 오면 아래 설정과 함수 경계를 맞춘다.
합의서의 미확정 항목을 임의로 합의 처리하지 않았다.

```mermaid
flowchart LR
  A[캐시 생성] --> P[BGE 커밋·캐시 지문 기록]
  P --> B[Python 3.13 학습·평가]
  B --> C[전달 폴더 5개 파일]
  C --> L[로컬 폴더 전달]
  C --> M[MLflow에 같은 폴더 보관]
  L --> V[담당자 검증 10건 비교]
  M --> V
  V --> D{규격·품질·검증 준비?}
  D -->|아직| W[대기·계획만 확인]
  D -->|모두 준비| R[관리자 reload]
  R --> S[준비 상태와 실제 버전 확인]
```

## 1. 지금 할 수 있는 것

PowerShell에서 **각 줄을 따로** 실행한다. 새 코드를 이미지에 반영하려면 한 번 빌드한다.
CPU 환경이면 아래 명령의 `ml-pipeline`을 `ml-pipeline-cpu`로 바꾼다.

```powershell
cd D:\SHI_PJT2\ml-pipeline
docker compose build ml-pipeline
docker compose run --rm ml-pipeline python -m ml_pipeline.ops export-bundle --version trial-001 --output data/10_delivery/trial-001
```

결과는 Windows의 `D:\SHI_PJT2\ml-pipeline\data\10_delivery\trial-001`에 남는다.
원래 학습 파일은 그대로 있고, 같은 전달 폴더는 덮어쓰지 않는다. 다음에는 다른 버전/폴더를 지정한다.

```text
trial-001/
  cache_intent_clean.parquet
  cache_emb.npy
  verifier_lgbm.pkl
  verifier_lgbm.txt
  meta.json
```

`meta.json`에는 실제 **학습 당시** Python·라이브러리 버전, BGE 커밋,
val 기준값/지표, test 품질 검사, 파일 해시, 캐시/벡터 내용과 행 순서 지문이 들어간다.
예전 파일에 정보가 없으면 `null`/미확인으로 남긴다. 내보낸 현재 PC 버전을 과거 학습 버전으로 꾸미지 않는다.

- `structure_passed: true`: 파일 구조·해시·행 순서·특징 순서·pkl/txt의 예측 일치 검사 통과.
- `deployable: true`: 기록된 생성 버전·학습 환경·품질 조건도 통과. **검증 10건/API 연결 완료 뜻은 아님.**
- `samples.status: pending`: 담당자의 검증 자료가 아직 없어 기다리는 상태.

현재 과거 모델은 생성 기록과 학습 버전 정보가 부족하며 test 정밀도도 기본 0.95 미만이라 운영 교체가 막힌다.
단순 포장으로 과거 정보를 복구하지 않는다. 다음 전체 `model_training`은 캐시 생성 기록을 함께 남긴다.
기존 후보만 쓰는 빠른 연구 비교는 계속 가능하되, 생성 기록 없는 모델은 운영 승격할 수 없다.

파일 확인과 서버 교체 계획 확인은 아래처럼 한다. **이 두 명령은 서버를 교체하지 않는다.**

```powershell
docker compose run --rm ml-pipeline python -m ml_pipeline.ops validate-bundle --bundle data/10_delivery/trial-001
docker compose run --rm ml-pipeline python -m ml_pipeline.ops reload-backend --bundle data/10_delivery/trial-001
```

## 2. 담당자에게 받아야 하는 것

| 받을 것 | 어디에 넣나 |
|---|---|
| 판정 함수·캐시 컬럼·반환값 규격 | `handoff.py`의 전달 경계와 `model_bundle.py`의 로더/판정 함수 |
| 확정된 서버 주소·API 경로·요청 본문·버전 응답 항목 | `conf/local/parameters_handoff.yml` |
| 관리자 토큰 | 각자 `.env`의 `BACKEND_ADMIN_TOKEN` |
| 실제 검증 10건 | `data/10_delivery/validation/sample_10.csv` |
| 담당자가 확인한 기대 결과 | 같은 위치의 `expected.json` |
| 모델 버전 표기 규칙 | `--version`과 서버가 보여주는 `model_version`을 동일하게 |

설정 틀은 [parameters_handoff.example.yml](parameters_handoff.example.yml)이다.
이 파일을 `conf/local/parameters_handoff.yml`로 복사하고 실제 값을 채운다.
`contract_confirmed: false`와 빈 주소/본문은 의도적인 대기 상태다.
샘플 형식도 현재 파이프라인 쪽 제안이다. 상대 형식이 다르면 CSV/JSON 읽는 경계를 맞춘다.

`sample_10.csv`: `id,text,category`, 중복 없는 id로 정확히 10건.
`expected.json`: 같은 id별 사전. `accepted`의 참/거짓이 필수이고 점수/답변 틀도 비교할 수 있다.

```json
{"검증건의id": {"accepted": true, "probability": 0.92345, "template": "담당자가 확인한 기대 답변"}}
```

이 JSON은 **형식 설명**이다. 수치/답변을 운영 검증에 그대로 사용하지 않는다.
[sample_10.template.csv](sample_10.template.csv)와 [expected.template.json](expected.template.json)은 빈 틀만 제공한다.
모델 출력으로 기대 결과를 자동 생성해서 통과시키는 명령은 없다.

실제 샘플과 답이 준비되면:

```powershell
docker compose run --rm ml-pipeline python -m ml_pipeline.ops validate-bundle --bundle data/10_delivery/trial-001 --samples data/10_delivery/validation/sample_10.csv --expected data/10_delivery/validation/expected.json --require-ready
```

구조/생성 근거/학습 환경/품질/10건 중 하나라도 미달이면 종료 코드가 실패다.
비교 오차는 `mlops.handoff.samples.tolerance`, 개수는 `count`로 설정한다.

## 3. MLflow로 같은 폴더 받기

새 코드로 모델을 등록하면 pyfunc 모델의 artifact에 `handoff/` 폴더도 저장된다.
모델 표시 버전은 현재 제안 구현에서 `run-<학습 run_id>`다. MLflow Registry 번호는 별도로 존재한다.
정식 표기 규칙이 오면 양쪽에서 맞춘다. 예전 등록 버전에는 이 폴더가 없으므로 새 코드로 등록해야 한다.

```powershell
docker compose run --rm ml-pipeline python -m ml_pipeline.ops fetch-bundle --model-uri models:/shi-semantic-cache@candidate --output data/10_delivery/received-001
```

받은 폴더도 로컬 전달과 같은 5개 파일이다. `candidate`는 연구 보관, `champion`은 운영 승인 모델이다.
이 명령은 다운로드만 하며 자동 승인/교체하지 않는다.

## 4. 실제 서버 교체

파일은 먼저 상대 서버가 볼 수 있는 위치로 전달한다. 파이프라인의 `/app/data/...`와
상대 서버의 `MODEL_DIR`가 같은 경로라고 가정하지 않는다. 확정 설정의 `reload_body`에는 **상대 서버가 읽을 위치/URI**를 쓴다.
MLflow 방식이면 승인된 별칭/버전의 폴더를 받는 작업도 상대 로더에 필요하다.

기본 `reload-backend`는 계획만 보여준다. 규격 확정·주소·토큰·기대 결과가 모두 준비되고 위 검증을 통과한 뒤에 실행한다.

```powershell
docker compose run --rm ml-pipeline python -m ml_pipeline.ops reload-backend --bundle data/10_delivery/trial-001 --samples data/10_delivery/validation/sample_10.csv --expected data/10_delivery/validation/expected.json --execute
```

실행 순서: 파일 검사 → 샘플 비교 → 현재 버전 읽기 → 토큰을 붙인 POST 1회 → 준비 상태 확인 → 목표 버전과 비교.
HTTP 200만으로 교체 성공 처리하지 않는다. 버전이 다르거나 시간 초과면 실패다.
실패한 POST는 자동 반복하지 않는다. 이 명령은 MLflow 별칭을 바꾸지 않는다.
복구는 **검증된 이전 폴더/URI**로 설정을 바꿔 같은 검사/교체 명령을 다시 실행한다.
실제 백엔드의 기존 요청 유지·실패 시 이전 모델 유지도 상대 담당과 통합 검증해야 한다.

## 5. 내부 추천 API로 먼저 시험할 때

내부 시험 API에 `/readyz`, `/api/model`, 관리자 토큰을 검사하는 `/admin/reload`를 추가했다.
새 모델은 별도로 읽고 검사하며 실패하면 기존 모델/버전/위치를 유지한다.
토큰이 비어 있으면 관리자 교체 기능이 비활성화된다.
**이 구현은 채팅 백엔드가 아니다.** 상대 서버의 동작이 이와 같다고 확정한 것도 아니다.

기본은 `MODEL_SOURCE=mlflow`. 로컬 시험은 `.env`에 `MODEL_SOURCE=local`,
`MODEL_DIR=/app/data/10_delivery/<준비된버전>`을 설정한다. 로컬 모드는 운영 조건/학습 라이브러리 일치를 요구한다.
`MODEL_THRESHOLD`, `SIMILARITY_THRESHOLD`가 비어 있으면 포장된 기본 기준을 사용한다.

내부 시험 API의 reload 본문:

```json
{"model_dir": "/app/data/10_delivery/준비된버전", "expected_version": "meta.json의모델버전"}
```

MLflow는 `model_dir` 대신 `model_uri`를 넣는다. 두 위치를 동시에 받을 수 없다.
`/api/model.model_version`은 meta.json 버전이며 `registry_version`은 MLflow 번호다.
기존 `/suggest.model_version`은 모니터링 호환을 위해 Registry 번호를 유지하고 `bundle_version`을 함께 반환한다.
