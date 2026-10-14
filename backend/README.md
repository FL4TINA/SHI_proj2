# semcache backend

소상공인 문의 답장 초안 API (FastAPI). 현재 단계: **B3 실제 모델(`local`, ML 전달본 2026-10-14)**, 저장소는 PostgreSQL.

> 판정기: `MODEL_SOURCE=local`이면 실제 모델(아래 "실제 모델"), `mock`이면 가짜 판정기, `none`이면 항상 미적중. 실제 모델은 샘플 검증을 통과했지만 ML 쪽 **운영 승인 전**이다 (루트 `CLAUDE.md`의 "임시 구현" 표 참고).

## 실행

### 1) PostgreSQL 켜기 (Windows 터미널, 저장소 루트에서)

```bash
docker compose up -d postgres
```

`docker compose ps`에서 `STATUS`가 `healthy`면 준비 완료. 한 번 켜 두면 PC를 다시 켜도 Docker Desktop과 함께 자동으로 켜진다.
DB가 꺼져 있으면 백엔드가 시작하지 못하고 "PostgreSQL에 연결할 수 없습니다" 에러를 낸다.

### 2) 백엔드 켜기 (dev container 터미널)

```bash
cd /workspace/backend
pip install -r requirements.txt
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000 --timeout-graceful-shutdown 3
```

- `--timeout-graceful-shutdown 3`: 실시간 연결(SSE, 화면이 열려 있는 동안 계속 열림)이 있으면 uvicorn이 끝나기를 기다리느라 **꺼지지 않고 `--reload`도 멈춘다** (2026-10-13 확인: 20초 넘게 안 꺼짐). 3초 뒤 연결을 끊고 끈다. 화면은 자동으로 다시 연결한다.
- 설정은 저장소 루트의 `.env`를 읽는다 (`.env.example` 참고). DB 접속 값은 `POSTGRES_*`.
- 서버가 시작할 때 `app` 스키마와 테이블 5개(conversations, messages, decisions, feedback, events)를 만든다. 이미 있으면 그대로 둔다.
- `OPENAI_API_KEY`가 비어 있으면 목업 답장(MockLLM)으로 동작한다. `GET /api/model`의 `llm_provider`로 확인.
- `MODEL_SOURCE=mock`이면 가짜 판정기로 캐시 적중 흐름(캐시 답장 2개, 비용 0원)을 볼 수 있다. `GET /api/model`의 `verifier`로 확인. `.env`를 바꾸면 백엔드를 다시 켠다 (`--reload`는 `.py`만 감지).

### 가짜 판정기 (`MODEL_SOURCE=mock`)

`data/mock_cache.csv`의 캐시 20개로 판정한다. 실제 모델과 같은 순서다 (유사도 필터 없음).

1. 가장 가까운 캐시: 대표 문의와 글자 단위로 비교한 유사도(`difflib`)가 가장 높은 캐시
2. 적중 확률: 유사도에서 시작해 **시점 단어**(금일·오늘·내일·~요일 등)나 **숫자**가 다르면 0.6을 곱한다
3. 확률 ≥ 기준값(`DEFAULT_THRESHOLD`, 0.8175606002894978)이면 적중. 미적중이어도 가장 가까운 캐시·답장 틀을 돌려준다

| 예 | 결과 |
|---|---|
| 금일 출고되나요? | 적중 (유사도 1.0) → 캐시 답장 2개 |
| 금요일 출고되나요? | 미적중 (유사도 0.95지만 시점 단어가 달라 확률 0.57) → AI 생성 |
| 몇 개 들어 있나요? | 적중, 빈칸 `{숫자}` |
| 복용 방법 알려주세요 | 적중, 답장 틀 1개뿐인 캐시 |
| 샘플 받을 수 있나요? | 적중, 두 답장이 같은 캐시 → 1개만 추천 |

글자 비교라 대표 문의와 거의 같은 문장만 적중한다 ("환불 되나요?"는 미적중). 예시 문의는 `GET /api/examples`.
- 브라우저: http://localhost:8000/docs 에서 직접 요청을 보내볼 수 있다.

## curl 예시

```bash
# 1) 대화 만들기
curl -s -X POST localhost:8000/api/conversations -H "Content-Type: application/json" -d '{"category": "식품"}'
# → {"conversation_id": 1}

# 2) 고객 메시지 보내고 답장 초안 받기 (threshold는 생략 가능, 기본 DEFAULT_THRESHOLD)
curl -s -X POST localhost:8000/api/conversations/1/messages -H "Content-Type: application/json" \
  -d '{"text": "주문한 빵 언제 받을 수 있나요?", "category": "식품"}'

# 3) 사장님이 답장을 고르면 피드백 기록 (reject가 아니면 final_text가 대화 기록에 들어간다)
curl -s -X POST localhost:8000/api/decisions/1/feedback -H "Content-Type: application/json"   -d '{"action": "llm", "final_text": "내일 오후 6시에 받아보실 수 있습니다."}'

# 4) 다른 답장(AI): 같은 메시지로 LLM 답장을 다시 만든다 (새 decision_id)
curl -s -X POST localhost:8000/api/decisions/1/regenerate

# 5) 통계와 최근 판정 목록
curl -s localhost:8000/api/stats
curl -s "localhost:8000/api/decisions?limit=20"

# 6) 처리 이력 로그 (LLM 호출만 보기)
curl -s "localhost:8000/api/logs?type=llm_call&limit=20"

# 7) 고객 목록 (최근에 메시지가 오간 고객부터)과 대화 하나 (메시지 전체 + 아직 처리하지 않은 추천)
curl -s localhost:8000/api/conversations
curl -s localhost:8000/api/conversations/1
```

응답 예시 (`source`가 `llm`이면 LLM이 만든 답장, `cache`면 캐시 답장):

```json
{
  "decision_id": 1, "hit": false, "source": "llm",
  "suggestions": [{"text": "주문하신 상품은 {날짜}에 받아보실 수 있습니다.", "slots": ["날짜"]}],
  "similarity": null, "hit_prob": null, "cluster": null, "threshold": 0.62,
  "skipped_by_filter": false, "llm_model": "gpt-4o-...",
  "input_tokens": 312, "output_tokens": 28, "cost_krw": 1.4840, "latency_ms": 1830
}
```

## 엔드포인트

| 메서드 | 경로 | 설명 |
|---|---|---|
| POST | `/api/conversations` | 대화(고객) 생성 `{category?, customer_name?}` → `{conversation_id, customer_name}`. 이름이 없으면 `고객 N` (N은 순번. 고객 화면 게스트는 `게스트 N`) |
| GET | `/api/conversations?limit=100` | 고객 목록 (최근 활동순): 이름, 업종, 마지막 메시지, `waiting`(마지막 메시지가 고객 메시지 = 답장 대기), `inquiry_type`(문의 구분 delivery/refund/purchase/question, 가장 최근 고객 메시지 기준. 적중 확률 ≥ 0.5면 캐시 의도(intent)로, 아니면 문장 단어로, 둘 다 아니면 문의 (`backend/app/inquiry.py`). 업종은 가장 최근 판정의 업종) |
| GET | `/api/conversations/{id}` | 대화 하나: 메시지 전체, `pending`(아직 처리하지 않은 답장 추천, 메시지 API와 같은 형식. 없으면 null) |
| POST | `/api/conversations/{id}/messages` | `{text, category, threshold?}` → 답장 초안 (`decision_id` 포함) |
| POST | `/api/decisions/{id}/feedback` | `{action, final_text?}` action: `template_1`·`template_2`(캐시 답장), `llm`, `edited`, `reject` |
| POST | `/api/decisions/{id}/regenerate` | 다른 답장(AI). 메시지 API와 같은 형식, 새 `decision_id` |
| GET | `/api/decisions?limit=20` | 최근 판정 목록 (피드백 포함) |
| GET | `/api/logs?limit=100&type=` | 처리 이력 로그 (최신순): 대화 생성·메시지·판정·LLM 호출·다시 생성·피드백·오류 |
| GET | `/api/stats` | 메시지·캐시 적중·LLM 호출·다시 생성·피드백 수, 실제 비용, `today_llm_cost_krw`·`daily_budget_krw`(하루 AI 비용 한도, 넘으면 LLM 대신 기본 안내 답장 `source: fallback`), `savings_rate`·`estimated_savings_krw`·`estimated_cost_without_cache_krw` (추정 절감액 = 캐시 적중 수 × LLM 호출 평균 비용, 캐시 없었을 때 비용 = 실제 비용 + 추정 절감액, 절감률 = 추정 절감액 ÷ 캐시 없었을 때 비용. LLM 호출이 없으면 null) |
| GET | `/api/simulation` | 기준값별 처리 비율·정밀도 곡선 `{source, model_version, evaluated_on, default_threshold, rows}` (시뮬레이션 화면용). 실제 모델이면 전달 폴더 `validation/threshold_curve.csv`, 아니면 임시 곡선 |
| GET | `/api/examples?category=` | 예시 문의 `[{category, text, expected}]` (`expected`: 지금 판정기 기준 hit/miss). 실제 모델이면 전달 폴더 `validation/category_examples.csv`, 아니면 임시 예시. 없는 업종 422 |
| GET | `/api/categories` | 업종 14개 (AI-Hub 데이터 기준) |
| GET | `/api/model` | 모델 상태(`status`), 판정 방식, 모델 이름·버전·`bundle_version`·`loaded_at` 등, LLM 제공자·모델 |
| GET | `/healthz`, `/readyz` | 상태 확인. `/readyz`는 DB가 꺼졌거나 처음 모델 로딩 전·실패면 503 |
| POST | `/admin/reload` | 모델 교체 (관리자 전용, 아래 "모델 교체") |

오류: 없는 대화·판정 404, 입력 검증 실패 422(버튼과 판정이 맞지 않는 경우 포함), 같은 판정에 피드백 중복 409,
LLM 호출 실패(15초 타임아웃·1회 재시도 후) 502, 판정 모델을 아직 못 불러옴 503.

## 실제 모델 (`MODEL_SOURCE=local`)

ML 전달본의 판정 패키지 `semcache_core`(1.1.0+full20261014)가 전달 폴더(`MODEL_DIR/<MODEL_VERSION>`)를 읽는다. 판정(BGE·E5 임베딩 → 가까운 캐시 → 앙상블(LightGBM 17.5% + 문자 SGD 82.5%) 점수 ≥ 기준값 0.7148)은 패키지 안에 있고, 백엔드는 결과 형식만 바꾼다. 패키지와 전달 폴더는 짝이 맞아야 한다 (1.1.0은 10-12 앙상블 폴더를 거절).

### 처음 한 번 준비
1. **ML 전달본** `semantic_cache_handoff_full_20261014/`(전체판, 임베딩 포함)을 `ml-pipeline/ML-model/`에 둔다 (드라이브로 전달, Git 제외).
2. **전달 폴더**: 그 안의 `runtime/model/` **내용**을 `ml-pipeline/data/10_delivery/full-source-split-20261014-precision95-maxcoverage-v1/`으로 복사한다 (약 3.3GB, 폴더 이름 = `meta.json`의 `model_version`). 업데이트 ZIP(임베딩 없음)을 받았다면 같은 임베딩의 `encoders/`를 복사해 넣는다 (`meta.json`의 파일 지문이 같을 때만).
3. **라이브러리 설치** (dev container, 저장소 루트에서. torch CPU판 등 약 1GB)
   ```bash
   pip install -r backend/requirements-ml.txt
   pip install --force-reinstall --no-deps ml-pipeline/ML-model/semantic_cache_handoff_full_20261014/runtime/semcache_core-1.1.0+full20261014-py3-none-any.whl
   ```
   - 설치 확인: 전달본 폴더에서 `python runtime/check.py --model-dir <전달 폴더>` → `PASS`, `cases` 10
   - 버전은 전달 폴더 `meta.json`과 같아야 한다. 다르면 "Model environment mismatch"로 로딩이 실패한다.
   - LightGBM은 시스템 라이브러리 `libgomp1`이 필요하다 (dev container Dockerfile에 들어 있음).
   - dev container를 만들거나 다시 빌드할 때 `.devcontainer/post-create.sh`가 전달본의 wheel을 찾으면 자동으로 설치한다 (없으면 건너뜀).
4. `.env`에 `MODEL_SOURCE=local`, `MODEL_DIR`, `MODEL_VERSION=full-source-split-20261014-precision95-maxcoverage-v1`, `MODEL_REQUIRE_READY=true` (`.env.example` 참고). 임베딩 모델은 전달 폴더 `encoders/`만 쓰고 내려받지 않는다.

### 동작
- 서버 시작 후 약 40초 동안 모델을 따로 읽고 샘플 10건(`validation/expected.json`: 적중 여부·캐시 번호·점수 ±0.01)을 검증한다 (그동안 `/readyz`·메시지 API 503). 검증이 실패하면 `/readyz`가 이유와 함께 503. 첫 판정 몇 번은 수 초가 걸려서 이 검증이 미리 데우는 역할도 한다.
- 메시지 판정은 CPU에서 약 0.1~0.4초. 메모리는 약 2~3GB.
- 업종 14개가 아니면 판정하지 않고 LLM으로 보낸다.
- 시뮬레이션 곡선은 전달 폴더 `validation/threshold_curve.csv` (2026-10-14 전달본에는 없어서 임시 곡선, ML 쪽에 요청), 예시 문의는 업종별 예시 파일이 없어서 검증 샘플 10건(`expected.json`)을 쓴다. 교체하면 함께 바뀐다.
- 판정 이유: 적중 accepted, 기준값 미달 below_threshold, 너무 짧음 too_short, 답장 틀 없음 no_template ("의도 애매"는 이 모델에 없음).
- 패키지는 빈칸 9종만 알아서 `{숫자}`를 "모르는 빈칸"으로 남기지만, 백엔드가 10종으로 다시 찾는다.
- 교체(`/admin/reload`) 때 임베딩 모델을 공유하지 않아 새 모델을 통째로 다시 읽는다 (약 40초, 그동안 메모리 약 2배).
- 기본 기준값은 `.env`의 `DEFAULT_THRESHOLD`가 아니라 전달 폴더의 `thresholds.json` 값이다 (`GET /api/model`의 `default_threshold`).
- `/admin/reload`는 **같은 패키지로 읽을 수 있는 폴더끼리만** 바꾼다. 패키지가 다른 모델(1.0.0 ↔ 1.1.0)은 아래 "되돌리기"처럼 패키지를 바꾸고 다시 시작한다.

### 되돌리기 (2026-10-14 모델 → 2026-10-12 앙상블)
옛 모델 폴더 `ml-pipeline/data/10_delivery/precision95-20261012-point-selected-contract1/`이 남아 있어야 한다. DB 변경은 없다 (판정 기록의 `model_version`으로 어느 모델의 판정인지 구분된다).
1. 개발(dev container): 1.0.0 wheel 재설치 → `.env`의 `MODEL_VERSION=precision95-20261012-point-selected-contract1` → 백엔드 다시 시작
   ```bash
   pip install --force-reinstall --no-deps ml-pipeline/ML-model/precision95_delivery_20261012/semcache_contract_delivery/dist/semcache_core-1.0.0+ensemble1-py3-none-any.whl
   ```
2. 배포: 1.0.0 wheel로 이미지 빌드 → `k8s/configmap.yaml`의 `MODEL_VERSION`을 옛 이름으로 → 적용 → 재배포
   ```bash
   docker compose build backend --build-arg SEMCACHE_WHEEL=ml-pipeline/ML-model/precision95_delivery_20261012/semcache_contract_delivery/dist/semcache_core-1.0.0+ensemble1-py3-none-any.whl
   ```
   ```bash
   kubectl apply -f k8s/configmap.yaml
   ```
   ```bash
   kubectl -n semcache rollout restart deployment/backend
   ```
3. 코드·문서: 브랜치 `New_Model`을 합치기 전이면 `EX`로 돌아가고, 합친 뒤면 그 커밋을 `git revert`
- `MODEL_REQUIRE_READY=false`: 샘플 검증을 건너뛴다 (검증 자료가 없는 묶음 시험용).
- 실제 모델 테스트: `RUN_MODEL_TESTS=1 python -m pytest tests/test_local_verifier.py` (기본 테스트에서는 건너뜀).

## 모델 교체 (`/admin/reload`)

파이프라인 담당이 새 모델을 올릴 때 부른다. 새 모델을 따로 다 읽은 뒤에 바꿔 끼우므로, 교체 중에도 기존 모델로 계속 답한다.
프론트엔드 프록시는 `/api`만 넘기므로 화면에서는 부를 수 없다. 토큰은 `.env`의 `MODEL_ADMIN_TOKEN` (비어 있으면 항상 401).

```bash
curl -s -X POST localhost:8000/admin/reload \
  -H "Authorization: Bearer $MODEL_ADMIN_TOKEN" -H 'Content-Type: application/json' \
  -d '{"version": "12"}'
# → 200 {"status": "reloaded", "model_version": "12", "previous_version": "mock-1", "load_seconds": 0.001}
curl -s localhost:8000/api/model   # model_version이 바뀌었는지 확인
```

| 응답 | 뜻 |
|---|---|
| 200 `reloaded` | 교체 성공. `version`을 생략하면 기본 모델 (실제 모델은 `@champion`) |
| 422 `failed` | 파일 누락·검증 실패·로딩 실패. **기존 모델을 그대로 쓴다** (`model_version`은 지금 쓰는 버전) |
| 409 `busy` | 이미 교체 중 |
| 401 | 토큰 없음·틀림, 또는 서버에 토큰 미설정 |

- 실제 모델(`local`)은 `version`이 `MODEL_DIR` 안의 폴더 이름이다 (영문·숫자·`.`·`_`·`-`만).
- 가짜 판정기(`mock`)는 받은 `version`을 `model_version`으로 기록만 한다 (판정 결과는 같음). 실제 모델 없이 교체 흐름과 파이프라인 스크립트를 시험하기 위한 것.
- 교체 성공은 처리 이력 로그에 `model_reload`로, 실패는 `error`로 남는다.
- 처음 시작할 때 실제 모델(`local`/`mlflow`)은 따로 읽으므로(약 25초) 그동안 `/readyz`·메시지 API가 503이다. 처음 로딩이 실패해도 서버는 켜져 있고, reload로 다시 시도할 수 있다.

## 구조

```
app/
  main.py      API 라우터
  settings.py  .env 읽기
  llm.py       LLMClient (OpenAILLM / MockLLM), 비용 계산
  prompts.py   답장 프롬프트, 빈칸 10종(SLOT_NAMES)·빈칸 찾기 ({날짜} 보존을 위해 string.Template 사용)
  verifier.py  캐시 판정 인터페이스, NoCacheVerifier, MockVerifier, LocalVerifier(실제 모델)
  model_manager.py  판정 모델 로딩 상태·무중단 교체(/admin/reload)
  pipeline.py  문맥 필터 → 캐시 판정 → (같은 답장 합치기, 요일 불일치 빼기) → LLM
  time_guard.py 요일 불일치 막기: 문의에 요일이 있는데 답장 틀의 금일·오늘 등과 어긋나면 그 답장 틀을 쓰지 않음 (임시 규칙)
  profiles.py  업종별 답장 가이드·가게 정보를 LLM 지시문에 넣기, 캐시 답장 {조직}을 택배사로 채우기 (배송 이야기일 때만)
  inquiry.py   문의 구분 (배송/환불/구매/문의): 확신 있으면 캐시 의도, 아니면 문장 단어
  db.py        PostgreSQL 테이블 정의(app 스키마), 연결, 테이블 생성
  store.py     대화·판정·피드백·로그 저장/조회 (db.py의 테이블 사용)
data/          가짜 판정기·화면용 임시 데이터 (실제 모델을 쓰면 곡선·예시는 전달 폴더 validation/에서 읽는다)
  mock_cache.csv       캐시 20개 ({숫자} 빈칸, 답장 1개, 같은 답장 2개인 캐시 포함)
  mock_simulation.csv  기준값 0.50~0.95 곡선 (임시 값)
  mock_examples.csv    업종별 예시 문의 + 가짜 판정기 기준 예상 결과
  category_profiles.json  14업종 답장 가이드(말투·주의 사항) + 시연용 가게 정보 + 자동으로 채울 빈칸 (가짜·실제 모델 모두 사용)
tests/         pytest (MockLLM·가짜 OpenAI 클라이언트·가짜 Verifier, 실제 API 호출 없음)
```

## 테스트

```bash
cd /workspace/backend
pytest
```

기본은 **SQLite 메모리 DB**로 실행한다 (PostgreSQL을 켜지 않아도 된다).
실제 PostgreSQL로 확인하려면 테스트용 DB `semcache_test`를 한 번 만들고(Windows 터미널), 주소를 주고 실행한다.
테스트는 테이블을 지우므로 DB 이름이 `_test`로 끝나지 않으면 실행을 거부한다.

```bash
docker compose exec postgres createdb -U semcache semcache_test
```

```bash
TEST_DATABASE_URL=postgresql+psycopg://semcache:change-me@host.docker.internal:5432/semcache_test pytest
```

## DB 직접 보기

Windows 터미널에서 psql로 접속한다.

```bash
docker compose exec postgres psql -U semcache -d semcache
```

```sql
\dt app.*                                                -- 테이블 목록
SELECT id, source, cost_krw FROM app.decisions ORDER BY id DESC LIMIT 5;
```

pgAdmin·DBeaver 같은 프로그램은 `localhost:5432`, 사용자·비밀번호·DB 이름은 `.env`의 `POSTGRES_*`로 접속한다.

## DB 초기화

테이블 구조를 바꿨거나(서버는 이미 있는 테이블을 고치지 않는다) 데이터를 모두 지우고 싶을 때 (Windows 터미널):

```bash
docker compose exec postgres psql -U semcache -d semcache -c "DROP SCHEMA app CASCADE"
```

그다음 백엔드를 다시 켜면 빈 테이블이 새로 만들어진다.
`.env`의 `POSTGRES_PASSWORD`를 바꾼 경우에는 DB를 처음부터 다시 만들어야 한다 (`docker compose down -v` 후 `up -d postgres`, **데이터가 모두 지워진다**).

## DB 변경 기록

서버는 이미 있는 테이블을 고치지 않는다. **이미 DB를 만들어 둔 PC**는 아래를 한 번씩 실행한다 (Windows 터미널, 저장소 루트).
빠뜨리면 서버가 시작할 때 `SchemaMismatchError: DB 구조가 코드와 다릅니다. 없는 칸: decisions.reason …`으로 멈춘다 (`db.py`의 `check_schema`, 2026-10-12 추가).
처음 DB를 만드는 PC는 실행하지 않아도 된다 (서버가 새 구조로 만든다).

| 날짜 | 변경 | 실행할 SQL |
|---|---|---|
| 2026-10-07 | 대화에 고객 이름(`customer_name`) 추가 (고객 목록) | 아래 |

```bash
docker compose exec -T postgres psql -U semcache -d semcache -c "ALTER TABLE app.conversations ADD COLUMN IF NOT EXISTS customer_name varchar(50); UPDATE app.conversations SET customer_name = '고객 ' || id WHERE customer_name IS NULL; ALTER TABLE app.conversations ALTER COLUMN customer_name SET NOT NULL;"
```

| 2026-10-12 | 판정 이유(`reason`) 추가. 이전 기록은 빈 값(화면에 표시 안 함) | 아래 |

```bash
docker compose exec -T postgres psql -U semcache -d semcache -c "ALTER TABLE app.decisions ADD COLUMN IF NOT EXISTS reason varchar(30);"
```

| 2026-10-13 | 대화별 자동 답장(`auto_reply`) 추가. 이전 대화도 켜짐(true)으로 시작 | 아래 |

```bash
docker compose exec -T postgres psql -U semcache -d semcache -c "ALTER TABLE app.conversations ADD COLUMN IF NOT EXISTS auto_reply boolean NOT NULL DEFAULT true;"
```

| 2026-10-14 | 고객 계정 표(`customers`)와 대화 ↔ 고객 연결(`conversations.customer_id`) 추가 (고객 화면 이메일 로그인). 이전 대화는 빈 값 = 게스트로 본다. 시연 계정은 서버가 켜질 때 자동으로 넣는다 | 아래 |

```bash
docker compose exec -T postgres psql -U semcache -d semcache -c "CREATE TABLE IF NOT EXISTS app.customers (id serial PRIMARY KEY, email varchar(255) NOT NULL UNIQUE, name varchar(50) NOT NULL, password_hash varchar(255) NOT NULL, created_at timestamptz NOT NULL); ALTER TABLE app.conversations ADD COLUMN IF NOT EXISTS customer_id integer REFERENCES app.customers(id); CREATE INDEX IF NOT EXISTS ix_app_conversations_customer_id ON app.conversations (customer_id);"
```

`customers` 표는 서버가 새로 만들 수 있지만, 칸 검사(`check_schema`)에서 멈추면 같은 작업이 함께 취소되므로 위 SQL에 표 만들기도 넣었다.

쿠버네티스 DB는 같은 SQL을 `kubectl -n semcache exec -it postgres-0 -- psql -U semcache -d semcache -c "..."`로 실행한다.
