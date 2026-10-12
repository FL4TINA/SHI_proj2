# 모델 전달과 교체: 규격 2

사용자 확정: **전체 문의 정책 1개**, BGE + LightGBM. 짧은 문의/CatBoost 정책은 이번 운영 묶음에 넣지 않는다.
학습과 서비스 모두 Python 3.13이며, 같은 `semcache_core` 버전·코드 지문을 사용한다.
실제 채팅 백엔드는 별도 저장소다. 이 프로젝트의 API는 연결 계약을 시험하는 추천 API다.
[2026-10-08 제품 아키텍처 검토](../history/architecture-review.md)에 연결 위치·실제 곡선·역할 분담을 정리했다.
제품 백엔드는 8000, 파이프라인 시험 API의 기본 호스트 포트는 8082다.

## 전달 폴더

```text
shi-semantic-cache/
├─ meta.json
├─ thresholds.json
├─ cache.parquet
├─ cache_emb.npy
├─ verifier_lgbm.txt
└─ validation/
   ├─ sample_10.csv
   └─ expected.json
```

- 캐시 열: `cluster_id,intent,category,rep_question,template_1,template_2,purity,size,consistency,fact_rate`.
- 캐시와 벡터의 행 순서는 반드시 같다. **658개로 잘라 맞추지 않는다.** 실제 학습 캐시의 행 수·차원을 기록한다. 보고서 모델을 전달하면 그 모델의 658개 캐시가 필요하다.
- 전달에는 pickle이 없다. 학습 원본 `.pkl`은 프로젝트 안에 유지하고, Export 때 `.txt`와 예측 일치 여부를 검사한다.
- BGE 가중치는 전달 번들에 포함하지 않는다. 서비스에 동일한 `embedding_revision`의 완성된 캐시를 준비한다. 기본 서비스는 캐시가 없으면 고정 버전을 자동 다운로드한다. 인터넷을 막으려면 `SERVING_EMBEDDING_SOURCE=cache_only`를 지정하고 완성된 모델을 미리 넣는다.
- `meta.json`: 실제 학습 환경 전체 버전 목록, `core_version/core_sha256`, 캐시 지문, 지표의 평가 집단, 파일 해시. 과거 기록이 없으면 미확인으로 둔다.
- 모델 표시: MLflow API의 `model_version`은 Registry 번호(예: `"12"`). meta의 `model_version`은 묶음 식별자이며 API에서 `bundle_version`으로 구분한다. 등록 번호를 얻기 전의 파일에 번호를 임의로 쓰지 않는다.

## 기준값은 한 곳에만

`thresholds.json`의 형식은 아래와 같다. 실제 값은 validation에서 선택한 값으로 채운다.

```text
similarity_filter: null 또는 실제 학습에 사용한 유사도 기준
policies.all.verifier: validation에서 확정한 모델 점수 기준
```

신규 기본 학습은 보고서처럼 **코사인 공통 필터 없음(null)**이다.
LightGBM/모델 비교의 기준은 실제 validation 점수 경계에서 고르고 소수점을 보존한다.
0.01 간격 곡선은 화면용이며 실제 운영 기준을 반올림하는 데 쓰지 않는다.
문서의 0.8175606002894978은 특정 모델의 값으로, 신규 모델에 강제 적용하지 않는다.
이전 모델에 0.8 필터가 있었다면 Export가 그 값을 보존한다. 파일 포장으로 새 실험 조건을 만들지 않는다.
`meta.json`과 환경변수에는 운영 기준값을 중복 저장하지 않는다.
AP는 필터가 없으면 전체 문의, 필터가 있으면 후보 집단의 값으로 범위를 기록한다.

## 공식 검증 10건

CSV: `case_id,text,category`, 중복 없는 문자열 case_id 10개. 기존 `id`도 호환한다.
JSON: case_id를 키로 한 객체 또는 case_id 필드가 있는 객체 목록.
`hit`(bool), `cluster_id`(문자/정수), `hit_prob`(0~1)가 필수다. 기존 `probability`도 호환한다.
추가 `similarity`, `policy="all"`, `threshold`, `templates`를 비교할 수 있다. 이름을 두 개 쓸 때 값이 다르면 거절한다.
답장 틀 비교를 원하면 `template`, `alternative_template`도 넣는다.
확률·유사도는 최대 절대 오차 **0.01**, hit·군집·policy·기준값·답장 틀은 정확 비교다.
실제 수치 허용 오차는 공식 CPU/GPU 검증 후 담당자와 확정한다. 오차를 키워 적중 변경을 통과시키지 않는다.
[CSV 양식](../templates/sample_10.template.csv), [기대값 양식](../templates/expected.template.json)은 비어 있다. 모델 담당이 확인한 실제 자료를 넣는다.

파이프라인은 Export 완료 전에 학습 환경에서 검사한다.
서비스는 새 모델을 읽은 뒤 자기 환경에서 같은 10건을 검사하고, 성공한 뒤 기존 모델과 교체한다.
검증 원문은 일반 로그에 남기지 않지만 전달 폴더에는 포함되므로 권한 있는 검증 자료만 사용한다.

## 실행

PowerShell에서 각 줄을 따로 실행한다. CPU 환경이면 `ml-pipeline`을 `ml-pipeline-cpu`로 바꾼다.

```powershell
cd D:\SHI_PJT2\ml-pipeline
docker compose build ml-pipeline
docker compose run --rm ml-pipeline python scripts/package_core.py --output data/10_delivery/packages
```

위 Docker 명령의 독립 wheel은 `data/10_delivery/packages/semcache_core-0.3.3-py3-none-any.whl`에 남는다. 백엔드에 wheel과 전달 폴더를 함께 제공한다.
[판정 패키지 사용법](../reference/core.md)에 환경 설치·판정 함수를 설명했다.

공식 자료가 아직 없으면 준비용 포장만 만들 수 있다. 운영 교체와 승격은 막힌다.

```powershell
docker compose run --rm ml-pipeline python -m ml_pipeline.ops export-bundle --version trial-001 --output data/10_delivery/trial-001 --prepare-only
```

실제 공식 자료가 준비되면 정식 Export한다. 같은 출력 폴더를 덮어쓰지 않는다.

```powershell
docker compose run --rm ml-pipeline python -m ml_pipeline.ops export-bundle --version release-001 --output data/10_delivery/release-001 --samples data/10_delivery/validation/sample_10.csv --expected data/10_delivery/validation/expected.json
docker compose run --rm ml-pipeline python -m ml_pipeline.ops validate-bundle --bundle data/10_delivery/release-001 --require-ready
```

MLflow 등록에도 같은 공식 자료를 넣으려면 `conf/local`의
`mlops.handoff.samples.path/expected`를 지정하고 `import-current`를 실행한다.
자료 없는 자동 학습은 연구 candidate로 보관할 수 있지만 운영 승인에는 사용할 수 없다.
모델을 새로 학습하면 확률과 적중 여부가 바뀔 수 있으므로 그 버전에 맞는 공식 기대값을 다시 확인한다.

## 서비스 API 계약

`POST /admin/reload`, `Authorization: Bearer <MODEL_ADMIN_TOKEN>`, 본문 `{"version":"12"}`.
서비스가 MLflow의 **지정 번호**를 내려받는다. reload 대상은 champion으로 자동 추정하지 않는다.
버전 생략 시 서비스는 `@champion`을 읽는다. 파이프라인 도구는 교체할 번호를 반드시 지정한다.
개발용 로컬 폴더는 `MODEL_SOURCE=local`, `MODEL_DIR=<폴더>`로 시작한다.

| 상황 | 응답 |
| --- | --- |
| 교체 완료 | 200: `status=reloaded,model_version,previous_version,load_seconds` |
| 파일·환경·코드·공식 샘플 검사 실패 | 422: `status=failed,reason,model_version` — 기존 모델 유지 |
| 이미 교체 중 | 409 |
| 토큰 없음/불일치 | 401 |

`/readyz`: 기존 모델과 DB가 준비됐으면 교체 중에도 200 `status=ready`; 최초 준비 중 또는 DB 실패는 503.
`/api/model`: 등록 모델 이름, Registry 번호, bundle 식별자, embedding revision, core version, loaded_at, 판정기 종류.
LLM 제공자와 업무 DB 상태는 실제 채팅 백엔드가 추가한다.
`/admin/reload`는 프론트 프록시에 공개하지 않고 파이프라인이 확정한 NodePort 주소로 직접 호출한다.
포트·서버 주소는 임의로 채우지 않는다.

같은 모델명/revision·pooling·접두사·토큰화·정규화·장치/자료형·최대 길이는 기존 객체를 재사용한다. revision이 다르면 기존 모델을 유지하며 새 객체를 준비하므로 두 가중치의 메모리를 확보해야 한다.

## 배포 순서와 복구

1. 학습·validation 기준 선택 → 공식 10건 검사 → Export/MLflow candidate 등록.
2. `conf/local/parameters_handoff.yml`에 실제 주소를 넣고 규격 확인 후 `contract_confirmed: true`.
3. 관리자 토큰은 `.env`의 `MODEL_ADMIN_TOKEN`에만 넣는다.
4. 아래 계획을 확인하고 `--execute`로 지정 버전을 교체한다.
5. 통합 `deploy-backend`가 품질 검사·교체·활성 확인·승격·재확인과 실패 복구를 묶어서 수행한다.

아래 12는 예시다. `import-current` 결과의 실제 candidate 번호로 바꾼다.
등록 모델의 폴더를 먼저 받아 검증한다. 별도로 Export한 release-001은 같은 학습 모델이어도
묶음 식별자가 다르므로 Registry 12의 검증 파일로 사용하지 않는다.

```powershell
docker compose run --rm ml-pipeline python -m ml_pipeline.ops fetch-bundle --model-uri models:/shi-semantic-cache/12 --output data/10_delivery/registry-12
docker compose run --rm ml-pipeline python -m ml_pipeline.ops deploy-backend --bundle data/10_delivery/registry-12 --version 12
docker compose run --rm ml-pipeline python -m ml_pipeline.ops deploy-backend --bundle data/10_delivery/registry-12 --version 12 --execute
```

reload의 기본 호출/확인 제한은 180초다. POST가 시간 초과/연결 단절로 끝나면 최대 10초 동안 GET으로 실제 결과만 추가 확인하고 POST를 반복하지 않는다.
HTTP 실패 응답과 결과 미확인을 구분한다. `reload-backend` 단독 명령은 별칭을 이동하지 않는다.
`deploy-backend`는 등록 artifact와 검증 파일이 동일한지 검사하고, 현재 정책으로 품질 검사 후 교체한다.
기존 Champion을 복구할 수 있는 준비 상태도 확인한다. 승격 전/후 서버가 재시작했거나 다른 버전이면 성공 처리하지 않는다.
실패 때 서버가 확실히 준비된 상태에서만 이전 모델·Champion/Previous를 복구한다.
서버가 교체 중/통신 불가, 별칭이 다른 작업에 의해 바뀜, 최초 배포에 이전 모델 없음 등의 경우는 `recovery_required` 기록을 남기고 수동 확인이 필요하다.
배포 기록은 `data/09_tracking/deployment/`에 토큰/원문 없이 저장한다.
미완료 기록이 있으면 다음 배포를 막는다. 프로세스가 중간에 종료됐어도 먼저 실제 상태를 확인한다.
서버와 별칭이 배포 완료 또는 이전 버전 복구 상태로 일치한 경우에만 아래 명령이 기록을 정리한다.
`실제기록ID`는 해당 폴더의 JSON 파일명에서 확장자를 제외한 값이다. 이 명령은 POST나 승격을 수행하지 않는다.

```powershell
docker compose run --rm ml-pipeline python -m ml_pipeline.ops reconcile-deployment --id 실제기록ID
```

`mlops.deployment.lock_dir`은 **모든 배포자가 같은 공유 볼륨**으로 연결해야 한다. 서로 다른 로컬 폴더의 잠금은 다른 PC를 막지 못한다.
개별 `promote`/`rollback` 명령도 같은 잠금 폴더를 사용한다. 외부 도구에서 별칭을 직접 바꾸면 이 잠금 범위에 들어오지 않는다.
서비스 재시작 기본값은 `@champion`이므로 확인 후 승격을 지연하지 않는다.
별칭은 `candidate/champion/previous`만 사용한다. stage 기능은 사용하지 않는다.
복구는 검증된 previous 번호를 명시해 reload하고, 확인한 뒤 이전 승인 버전으로 별칭을 복구한다.

## 아직 담당자와 확정할 것

품질 숫자는 **검토안**이다: validation 정밀도 ≥95%, 추천 ≥200건, 동일 validation 자료에서 Champion 대비 처리 비율 감소 ≤1%p.
기존 test 최소 정밀도·추천량 검사와 사람 검토도 유지한다.
`mlops.promotion.quality_policy_confirmed: false`이므로 합의 전에는 승격되지 않는다.
보고서의 정밀도는 의도 일치율이며 실제 답장 정확도 95% 보장을 뜻하지 않는다.
공식 샘플/기대값, 실학습 모델의 기록, 품질 승인, 백엔드 주소/메모리 한도, 실제 채팅 서버 통합 검증이 필요하다.

파이프라인 교체 도구는 `/api/model`의 Registry `model_version`과 `bundle_version`을 모두 확인한다. 다른 파일을 검증한 뒤 다른 등록 모델을 교체했다고 성공 처리하지 않는다.

## ML 답변서의 실제 실험 모델

답변서의 `BGE_LightGBM_trial2`는 최적 **496 iteration**, 기본 기준값 **0.8175606002894978**이다.
이 숫자를 신규 학습의 기본값으로 고정하지 않는다. Export는 모델/메타에 기록된 최적 iteration을 명시하고 그 범위의 원본 예측과 native 파일을 비교한다.
저장 모델이 `model`/`clf`/`classifier` 중 하나와 `best_iteration`을 담은 묶음이어도 읽을 수 있다. 충돌하거나 실제 나무 수 범위를 벗어나면 거절한다.
`meta.json`에 best_iteration·encoder 조건·특징 schema 지문·답장 누락/중복 집계를 기록한다.
현재 실험의 .pkl을 받았다는 이유로 과거 학습 환경/새 코어 검증 결과를 만들어 적지 않는다.
