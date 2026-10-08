# 「ML 모델-백엔드 연결 합의서」 검토 의견 (서비스 서버 쪽)

> 작성: 2026-10-07 · 대상: **ML 파이프라인 담당**
>
> ✅ **2026-10-08 답변 받음**: [`ML_답변_2026-10-07.md`](ML_답변_2026-10-07.md) (질문 번호 P-01~P-12). ML 쪽 AI가 정리한 답변안이라 팀원의 사람 확인 전이므로 이 문서의 `[ ]`·답변 칸은 그대로 둔다. 반영 결과는 [`../PROGRESS.md`](../PROGRESS.md) 5-2.
>
> [`ML 모델-백엔드 연결 합의서.md`](ML%20모델-백엔드%20연결%20합의서.md)를 서비스 서버(이 저장소의 FastAPI 백엔드) 입장에서 검토했다.
> 함께 참고한 자료: [`../답장도우미_모델_성능_비교_보고서.docx`](../답장도우미_모델_성능_비교_보고서.docx) (2026-10-07, 학습 담당).
> 학습 담당에게 보내는 질문은 [`ML_연결_합의_모델.md`](ML_연결_합의_모델.md)에 따로 있다.
>
> 항목마다 **제안**을 적었다. 합의되면 `[ ]`를 `[x]`로 바꾸고 **답변** 칸에 적는다.

### 이 문서에 나오는 용어

| 용어 | 뜻 |
|---|---|
| 서비스 서버 (백엔드) | 이 저장소의 FastAPI 서버. 채팅 화면의 요청을 받아 캐시 판정 → (미적중이면) LLM 호출 → 기록까지 처리한다 |
| 판정 패키지 | 학습 담당이 만드는 `semcache_core` (특징 33개 계산·전처리·판정 함수). 서비스 서버가 import해서 쓴다 |
| 전달 폴더 | 합의서 4장의 `shi-semantic-cache/` |

---

## 요약

| 구분 | 항목 수 | 내용 |
|---|---|---|
| ✅ 그대로 수용 | 6 | 무중단 교체 규칙, 배포 순서, Python 3.13, LightGBM `.txt`, 관리자 토큰, 완료 기준 |
| 🔴 꼭 고쳐야 함 | 3 | 전달 폴더에 **캐시 데이터 파일** 없음, **판정 패키지** 언급 없음, 분류기 종류가 보고서와 다를 수 있음 |
| 🟡 맞춰야 함 | 4 | 기준값 위치 중복, 기준값·지표 예시, 라이브러리 버전 |
| 🟡 정해야 함 | 8 | reload 대상·다운로드 주체·응답 방식, 샘플 검증 위치, `expected.json` 형식, 품질 기준, 메모리, MLflow 별칭 |

---

## 1. 그대로 수용하는 것 ✅

| 합의서 | 서비스 서버 쪽 구현 |
|---|---|
| 8장 무중단 교체 (새 모델을 다 읽고 검증한 뒤 교체, 실패하면 기존 유지) | 그대로 구현한다 |
| 10장 배포 순서, 13장 Rollback | 서비스 서버는 `/admin/reload`, `/readyz`, `/api/model`을 제공한다 |
| 2장 Python 3.13 | 서비스 서버도 3.13 |
| 4장 `verifier_lgbm.txt` (LightGBM 자체 형식) | pickle 호환 문제가 없어서 좋다 |
| 14장 `MODEL_ADMIN_TOKEN` 환경 변수 | 서비스 서버 `.env`에서 읽는다 (git에 올리지 않음) |
| 15장 완료 기준 | 서비스 서버 쪽 항목(아래 6장)을 모두 맞춘다 |

---

## 2. 꼭 고쳐야 하는 것 🔴

| | # | 문제 | 제안 | 답변 |
|---|---|---|---|---|
| [ ] | 2-1 | **전달 폴더에 캐시 데이터가 없다.** `cache_emb.npy`는 벡터뿐이라, 적중했을 때 보여줄 **답장 틀 2개**·대표 문의·인텐트, 그리고 LightGBM 입력인 **군집 품질 특징**(purity, consistency 등)이 없다 | `cache.parquet`(캐시 658개, 행 순서는 `cache_emb.npy`와 같게)를 전달 폴더에 추가 | |
| [ ] | 2-2 | **판정 코드가 어디서 오는지 없다.** 특징 33개 계산·전처리가 학습 때와 같아야 결과가 같다 | 학습 담당이 `semcache_core` 패키지로 제공하고, `meta.json`에 패키지 버전(`core_version`)을 기록. 모델과 코드 버전이 맞지 않으면 승격하지 않는다 | |
| [ ] | 2-3 | **분류기가 LightGBM 하나만 있다.** 보고서에서 짧은 신규 표현 정책은 CatBoost가 선정됐다 | 학습 담당의 결정(정책 1개 / 3개)에 따라 전달 폴더 구조를 정한다. 3개면 CatBoost 모델과 신규 표현 판단용 학습 원문 목록이 필요하다 | |

### 제안 전달 폴더 구조

```text
shi-semantic-cache/
├── meta.json            버전·지표 (아래 3장)
├── thresholds.json      기준값 (여기에만 둔다)
├── cache.parquet        캐시 658개: cluster_id, intent, category, rep_question, template_1, template_2, 군집 품질 특징   ← 추가
├── cache_emb.npy        캐시 벡터 (cache.parquet과 행 순서 같음)
├── verifier_lgbm.txt    LightGBM 판정 모델
└── validation/          ← 추가 (서비스 서버가 교체 전 테스트 추론에 사용)
    ├── sample_10.csv
    └── expected.json
```

정책을 3개 쓰면 `verifier_short_new.cbm`(CatBoost), `known_texts.txt`(학습 원문 목록 또는 해시)를 추가한다.
bge-m3 가중치(약 2GB)는 폴더에 넣지 않고, 서비스 서버가 `embedding_revision`으로 받아 `HF_HOME`에 캐시한다.

---

## 3. 맞춰야 하는 것 🟡

| | # | 문제 | 제안 | 답변 |
|---|---|---|---|---|
| [ ] | 3-1 | 기준값이 `thresholds.json`과 `meta.json`의 `thresholds` **두 곳**에 있다 | `thresholds.json`에만 둔다 (두 값이 달라지면 어느 쪽이 맞는지 알 수 없다) | |
| [ ] | 3-2 | 기준값 예시(유사도 0.85 / 판정 0.7)가 회의(0.8 / 0.76)·보고서("코사인 0.8 공통 필터는 사용하지 않았다")와 모두 다르다 | 학습 담당이 확정한 실제 구조·값으로 바꾼다. 아래 형식 제안 | |
| [ ] | 3-3 | `metrics`가 accuracy·precision·recall·f1인데, 보고서의 서비스 지표는 **정밀도·처리 비율·AP**이다. 예시 precision 0.93은 목표 95%보다 낮다 | 보고서 기준으로 맞추고, 어느 데이터에서 잰 값인지(`evaluated_on`) 적는다 | |
| [ ] | 3-4 | torch **2.11.0** (회의 문서는 2.14). transformers·tokenizers·pyarrow 버전이 없다 | 학습 환경 `pip freeze` 기준으로 확정 (CatBoost를 쓰면 추가) | |

### `thresholds.json` 형식 제안

```json
{
  "similarity_filter": null,
  "policies": {
    "all": {"verifier": 0.00}
  }
}
```

- `similarity_filter`: 유사도 필터를 쓰지 않으면 `null`.
- 정책을 3개 쓰면 `short`, `short_new`를 추가. 값은 학습 담당이 validation에서 정한 값.

### `meta.json` 수정 제안 (바뀐 부분만)

```json
{
  "core_version": "0.1.0",
  "metrics": {
    "evaluated_on": "validation",
    "all": {"precision": 0.9500, "coverage": 0.2701, "ap": 0.9028}
  }
}
```

- `thresholds`는 빼고 `thresholds.json`만 쓴다.
- `coverage` = 처리 비율 (전체 문의 중 캐시로 추천한 비율).

---

## 4. 정해야 하는 것 🟡

| | # | 문제 | 제안 | 답변 |
|---|---|---|---|---|
| [ ] | 4-1 | **reload가 어떤 모델을 읽는지 없다.** 10장 순서상 Champion 승격 **전에** reload하므로 champion이 아니라 candidate를 읽어야 한다 | 요청 본문에 버전을 지정한다 (아래 5장) | |
| [ ] | 4-2 | **"새 모델 다운로드"를 누가 하는지 없다** | 서비스 서버가 MLflow에서 지정 버전의 artifact를 받는다 (`MODEL_SOURCE=mlflow`). 개발 중에는 폴더 경로로도 받는다 (`MODEL_SOURCE=local`) | |
| [ ] | 4-3 | **reload 응답 방식이 없다** (로딩 약 25초) | 끝날 때까지 기다렸다가 결과를 돌려준다 (호출 쪽 타임아웃 180초). 진행 중에 또 부르면 409 | |
| [ ] | 4-4 | **교체 중 `/readyz`** | 처음 시작해서 모델이 없을 때만 503. 교체 중에는 기존 모델로 서비스하므로 200 | |
| [ ] | 4-5 | **sample_10 검증 위치**: 10장에서 reload 전에 검증하는데, 서비스 서버에 올리기 전에는 서비스 환경에서 돌려볼 수 없다 | 8장의 "테스트 추론" 단계에서 서비스 서버가 `validation/`으로 직접 검증하고, 실패하면 교체하지 않는다. 파이프라인은 Export 전에 학습 환경에서 같은 검증을 한 번 더 한다 | |
| [ ] | 4-6 | **`expected.json` 형식·허용 오차가 없다** | 학습 담당에게 제안함 ([`ML_연결_합의_모델.md`](ML_연결_합의_모델.md) 7장). 확률 ±0.01 (CPU FP32와 GPU FP16 차이 감안), `hit`·`cluster_id`는 정확히 일치 | |
| [ ] | 4-7 | **품질 기준(Quality Gate) 숫자가 없다.** 보고서 결론은 "95% 이상을 보장한다고 주장할 수 없다" | 예: validation 정밀도 ≥ 0.95 그리고 처리 비율 ≥ 현재 Champion − 1%p. 학습 담당과 함께 정한다 | |
| [ ] | 4-8 | **교체 중 메모리가 두 배**: 새 모델을 다 읽을 때까지 기존 모델을 유지하므로 bge-m3(약 2GB)가 두 벌 올라간다 | `embedding_revision`이 같으면 bge-m3는 그대로 쓰고 캐시·분류기만 새로 읽는다. 다르면 두 벌을 감안해 쿠버네티스 메모리 한도를 잡는다 | |
| [ ] | 4-9 | **MLflow 상태 관리**: MLflow의 stage 기능(Staging/Production)은 더 이상 권장되지 않는다 | 별칭으로 관리: `@candidate`, `@champion`, `@previous`. Experiment는 별칭 없음 | |
| [ ] | 4-10 | **서버 재시작 시 읽는 모델**: candidate를 reload한 뒤 승격 전에 서비스 서버가 재시작되면 champion으로 돌아간다 | 서비스 서버는 시작할 때 항상 `@champion`을 읽는다. 승격은 확인 직후 바로 한다 | |

---

## 5. 서비스 서버 API 제안 (합의서 7장 구체화)

### `POST /admin/reload`

```http
POST /admin/reload
Authorization: Bearer <MODEL_ADMIN_TOKEN>
Content-Type: application/json

{"version": "12"}
```

- `version`: MLflow 등록 모델 `shi-semantic-cache`의 버전. 생략하면 `@champion` (롤백 시 `@previous`의 버전을 넣는다).

| 상황 | 응답 |
|---|---|
| 성공 | `200 {"status": "reloaded", "model_version": "12", "previous_version": "11", "load_seconds": 24.3}` |
| 파일 누락·meta.json 오류·검증 실패·로딩 실패 | `422 {"status": "failed", "reason": "...", "model_version": "11"}` (기존 모델 유지) |
| 이미 교체 중 | `409` |
| 토큰 없음·틀림 | `401` |

### `GET /api/model`

합의서 예시 필드를 넣고, 서비스 서버가 이미 돌려주는 필드는 유지한다.

```json
{
  "model_name": "shi-semantic-cache",
  "model_version": "12",
  "embedding_revision": "abc123",
  "core_version": "0.1.0",
  "loaded_at": "2026-10-07T13:05:00+09:00",
  "verifier": "mlflow",
  "llm_provider": "openai",
  "llm_model": "gpt-4o"
}
```

### `GET /readyz`

| 상황 | 응답 |
|---|---|
| 모델·DB 준비됨 (교체 중 포함) | `200 {"status": "ready"}` |
| 처음 시작해서 모델 로딩 중, 또는 DB 연결 안 됨 | `503 {"status": "not ready", "reason": "..."}` |

### 접근 범위
`/admin/reload`는 화면(프론트엔드)을 거쳐서는 부를 수 없게 한다 (프론트엔드 프록시는 `/api`만 넘긴다). 파이프라인은 쿠버네티스 NodePort로 서비스 서버에 직접 접속한다.

---

## 6. 서비스 서버가 구현할 것 (합의서 15장 대응)

| 합의서 완료 기준 | 서비스 서버 작업 | 상태 |
|---|---|---|
| Backend 모델 로딩 가능 | `MODEL_SOURCE=local` / `mlflow` 판정기 (판정 패키지 사용) | 판정 패키지 받은 뒤 |
| `/readyz` 구현 | DB 확인은 구현됨, 모델 로딩 상태 추가 | 일부 완료 |
| `/api/model` 구현 | 위 필드 추가 | 예정 |
| `/admin/reload` 구현, 관리자 인증 적용 | 위 5장 형식 | 예정 (실제 모델 없이 가짜 모델로 먼저 구현·테스트 가능) |
| 무중단 reload, 실패 시 기존 모델 유지 | 새 모델을 따로 읽고 검증한 뒤 교체 | 예정 |
| sample_10 검증 | 교체 전 테스트 추론 | `validation/` 받은 뒤 |
| rollback | `{"version": "<previous 버전>"}`로 reload | reload 구현 후 |
