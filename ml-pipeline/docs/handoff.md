# 모델 전달과 교체: 규격 2

사용자 확정: **전체 문의 정책 1개**, BGE + LightGBM. 짧은 문의/CatBoost 정책은 이번 운영 묶음에 넣지 않는다.
학습과 서비스 모두 Python 3.13이며, 같은 `semcache_core` 버전·코드 지문을 사용한다.
실제 채팅 백엔드는 별도 저장소다. 이 프로젝트의 API는 연결 계약을 시험하는 추천 API다.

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
- BGE 가중치는 전달하지 않는다. 서비스가 `embedding_revision`으로 받아 `HF_HOME`에 저장한다.
- `meta.json`: 실제 학습 환경 전체 버전 목록, `core_version/core_sha256`, 캐시 지문, 지표의 평가 집단, 파일 해시. 과거 기록이 없으면 미확인으로 둔다.
- 모델 표시: MLflow API의 `model_version`은 Registry 번호(예: `"12"`). meta의 `model_version`은 묶음 식별자이며 API에서 `bundle_version`으로 구분한다. 등록 번호를 얻기 전의 파일에 번호를 임의로 쓰지 않는다.

## 기준값은 한 곳에만

`thresholds.json`의 형식은 아래와 같다. 실제 값은 validation에서 선택한 값으로 채운다.

```text
similarity_filter: null 또는 실제 학습에 사용한 유사도 기준
policies.all.verifier: validation에서 확정한 모델 점수 기준
```

신규 기본 학습은 보고서처럼 **코사인 공통 필터 없음(null)**이다.
이전 모델에 0.8 필터가 있었다면 Export가 그 값을 보존한다. 파일 포장으로 새 실험 조건을 만들지 않는다.
`meta.json`과 환경변수에는 운영 기준값을 중복 저장하지 않는다.
AP는 필터가 없으면 전체 문의, 필터가 있으면 후보 집단의 값으로 범위를 기록한다.

## 공식 검증 10건

CSV: `id,text,category`, 중복 없는 id 10개.
JSON: 같은 id별 `hit`(bool), `cluster_id`(문자/정수), `probability`(0~1)가 필수다.
답장 틀 비교를 원하면 `template`, `alternative_template`도 넣는다.
확률은 절대 오차 **0.01**, hit와 군집 번호는 정확히 일치해야 한다.
[CSV 양식](sample_10.template.csv), [기대값 양식](expected.template.json)은 비어 있다. 모델 담당이 확인한 실제 자료를 넣는다.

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

위 Docker 명령의 독립 wheel은 `data/10_delivery/packages/semcache_core-0.1.0-py3-none-any.whl`에 남는다. 백엔드에 wheel과 전달 폴더를 함께 제공한다.
[판정 패키지 사용법](core.md)에 환경 설치·판정 함수를 설명했다.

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

같은 BGE revision·장치·최대 길이는 기존 객체를 재사용한다. revision이 다르면 기존 모델을 유지하며 새 객체를 준비하므로 두 가중치의 메모리를 확보해야 한다.

## 배포 순서와 복구

1. 학습·validation 기준 선택 → 공식 10건 검사 → Export/MLflow candidate 등록.
2. `conf/local/parameters_handoff.yml`에 실제 주소를 넣고 규격 확인 후 `contract_confirmed: true`.
3. 관리자 토큰은 `.env`의 `MODEL_ADMIN_TOKEN`에만 넣는다.
4. 아래 계획을 확인하고 `--execute`로 지정 버전을 교체한다.
5. `/readyz`와 `/api/model`의 실제 Registry 번호와 묶음 식별자가 맞는지 확인한 직후 `promote`한다.

아래 12는 예시다. `import-current` 결과의 실제 candidate 번호로 바꾼다.
등록 모델의 폴더를 먼저 받아 검증한다. 별도로 Export한 release-001은 같은 학습 모델이어도
묶음 식별자가 다르므로 Registry 12의 검증 파일로 사용하지 않는다.

```powershell
docker compose run --rm ml-pipeline python -m ml_pipeline.ops fetch-bundle --model-uri models:/shi-semantic-cache/12 --output data/10_delivery/registry-12
docker compose run --rm ml-pipeline python -m ml_pipeline.ops reload-backend --bundle data/10_delivery/registry-12 --version 12
docker compose run --rm ml-pipeline python -m ml_pipeline.ops reload-backend --bundle data/10_delivery/registry-12 --version 12 --execute
docker compose run --rm ml-pipeline python -m ml_pipeline.ops promote --version 12
```

reload는 동기 응답, 총 확인 제한 180초이며 POST를 자동 반복하지 않는다. reload 명령 자체는 별칭을 이동하지 않는다.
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
