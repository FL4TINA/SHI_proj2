# ARCHITECTURE.md 검토와 백엔드 연결

> 이 문서는 당시 검토·작업 이력입니다. 아래 버전·성능·검증 건수는 당시 기록이며 현재 실행 결과가 아닙니다. 현재 사용법은 [작업실](../guides/workbench.md), 현재 규격은 [전처리](../reference/preprocessing.md)와 [백엔드 전달](../contracts/handoff.md)을 따릅니다.

기준: 사용자가 제공한 2026-10-08 `ARCHITECTURE.md` (B2 가짜 판정기까지).
이 문서는 전체 제품의 구조다. `ml-pipeline`은 제품에 넣을 모델을 만드는 별도 프로젝트다.
원본 아키텍처 문서는 수정하지 않았다.

```text
ml-pipeline: 원천 데이터 → 전처리 → BGE/캐시 → 모델 학습/비교
                                      → validation 기준 → test 평가
                                      → semcache_core wheel + 모델 폴더 + 곡선
                                                           │ 전달
                                                           ▼
backend/app/verifier.py: local 또는 mlflow로 모델 읽기 → recommend()
backend/app/pipeline.py: 문맥 필터 → recommend → 답장 정리 → 캐시 또는 LLM → PostgreSQL 기록
                                                           │
frontend: 추천 확인 → 빈칸 채우기/수정 → 사장님이 사용
```

## 비교 결과

| 문서의 요구 | 파이프라인 상태 |
| --- | --- |
| Python 3.13, bge-m3, LightGBM | 일치. 특징은 2026-10-08 최신 전처리 문서에 맞춰 33→11개로 갱신. 같은 `semcache_core` 계산을 학습·서비스에서 공유 |
| 유사도 공통 필터 없음, all 정책 | 신규 학습 기본값 일치. 과거 필터 모델은 조용히 바꾸지 않음 |
| `recommend(text, category, threshold=None)` | 일치. hit/similarity/hit_prob/cluster/templates/policy 반환 |
| 요청별 기준 변경 | 일치. 해당 요청만 변경, 파일/공유 Engine 기본값은 유지 |
| 빈/중복 답장 제외, 최대 2개 후보 | 일치. 미적중에도 LLM 참고용 후보 제공 |
| 정확한 validation 기준 사용 | 수정: 학습·모델 비교 기준 선택에 실제 점수 경계 사용. 0.01 눈금으로 반올림하지 않음 |
| 시뮬레이션의 임시 CSV 교체 | 추가: 실제 validation 곡선 6열 CSV + 근거 JSON 생성/MLflow 기록 |
| 백엔드 8000, 프론트 5173, DB 5432 | 분리: 파이프라인 시험 API의 기본 호스트 포트는 8082 |
| 새 모델 검증 후 교체, 실패하면 이전 모델 유지 | 시험 API와 전달/교체 도구에 구현됨. 실제 백엔드 구현은 별도 확인 필요 |
| 문맥 필터·OpenAI/MockLLM·PostgreSQL·피드백 | 백엔드 담당 영역. 모델 학습 노드에서 실행하지 않음 |
| React 5개 탭·Vite 프록시·슬롯 편집 | 프론트/백엔드 담당 영역. Kedro Viz/작업실은 학습 관리 화면 |
| `MODEL_SOURCE=none/mock/local/mlflow` | none/mock는 실제 백엔드 개발 판정기. 이 프로젝트의 시험 API는 local/mlflow만 사용 |

## 기준값과 캐시 수

문서의 **0.8175606002894978**, **658개 캐시**는 특정 ML 모델의 결과다.
다른 자료로 재학습한 모델에 그 숫자를 강제로 붙이면 모델·캐시·기준이 서로 달라진다.
그 모델을 연결할 때는 실제 658행 캐시/벡터/선택 LightGBM/기준값을 함께 받아야 한다.
신규 학습에서는 실제 validation 기준과 캐시 수를 기록한다.

운영 기준은 **전달 폴더 `thresholds.json`**에서 읽는다. 백엔드는 local/mlflow 사용 시
요청에 기준이 없으면 `None`을 그대로 `recommend`에 전달한다.
백엔드의 `DEFAULT_THRESHOLD`는 none/mock의 개발용 기준과 구분해야 한다.
사용자가 요청에 숫자를 명시했을 때만 그 요청의 override로 사용한다.
화면 눈금 0.82로 모델의 기본 0.8175606…을 대체하지 않는다.

## 실제 백엔드에 붙일 자리

백엔드의 `backend/app/verifier.py`에 모델을 한 번 읽는 판정기를 연결한다.
아래는 연결 예시이며, 실행 중인 백엔드 파일을 자동으로 수정하거나 배포하지 않는다.

```python
from semcache_core import load

class LocalVerifier:
    def __init__(self, model_dir):
        self.engine = load(model_dir, device="cpu")

    def recommend(self, text, category, threshold=None):
        return self.engine.recommend(text, category, threshold)
```

`backend/app/pipeline.py`에서 문맥 필터를 통과한 뒤 위 메서드를 호출한다.
미적중이면 `templates`를 참고 답장으로만 LLM에 제공한다. 참고 후보가 사실을 보장하지 않는다.
문맥 필터가 건너뛴 메시지는 모델의 miss와 구분해 `skipped_by_filter`로 저장한다.

`MODEL_SOURCE=local`은 wheel 설치 후 `MODEL_DIR`의 완성 폴더를 읽는다.
`mlflow`는 백엔드가 지정 Registry 버전을 내려받고 같은 wheel/폴더 검사로 읽는다.
검증이 끝난 새 객체만 활성 객체와 교체한다. 실행 중인 객체의 기준/경로를 수정하지 않는다.
API 요청·DB 기록·사장님 피드백·LLM 비용은 기존 백엔드 구조를 사용한다.

## 시뮬레이션 데이터 전달

`model_training`, `evaluation`, `full`, 빠른 모델 재학습에 포함된 평가가 다음 파일을 만든다.

```text
data/08_reporting/backend/
├─ validation_threshold_curve_all.csv
├─ simulation_metadata.json
└─ manifest.json
```

CSV 열: `threshold,hit_rate,accuracy,correct_per_100,wrong_per_100,llm_per_100`.
0.50~0.95의 화면용 눈금에 실제 모델 선정 기준 행도 포함한다.
`accuracy`는 추천된 문의의 **인텐트 정밀도**, 추천 0건이면 결측이다.
LLM 비율은 미적중을 fallback으로 보낸다는 시나리오다. 문맥 필터·실제 LLM 성공 호출·비용은 실측하지 않는다.
고객 원문과 실제 답장 틀은 이 곡선에 포함하지 않는다.
MLflow에는 `Artifacts/reports/backend_simulation`으로 기록한다.
운영 모델의 버전과 다른 연구 곡선을 현재 서비스 성능으로 표시하면 안 된다.

이미 학습한 모델의 새 곡선을 만들려면 앱 코드 빌드 후 평가를 다시 실행한다.
저장된 validation/test 점수를 사용하므로 이 명령은 BGE나 모델을 새로 학습하지 않는다.
검증 기준/평가 파일은 갱신되며, 운영 모델 교체는 별도 전달/승인 과정으로 진행한다.

```powershell
docker compose run --rm ml-pipeline kedro run --pipelines evaluation
```

백엔드 CSV 리더의 실제 파일명·응답 구조는 이 workspace에 없으므로 이 CSV로 바꾸는 연결은
백엔드 담당자가 확인해야 한다. 예시 문의는 비식별/검토된 묶음을 별도로 받아야 하며 자동 생성하지 않는다.

## 포트와 실행 위치

| 역할 | 위치 / 호스트 포트 |
| --- | --- |
| 실제 채팅 백엔드·프론트 | 기존 dev container, 8000 / 5173 |
| 제품 PostgreSQL | Windows 루트 Compose, 5432 |
| 파이프라인 MLflow / Viz / 작업실 | 별도 Compose, 5000 / 8080 / 8081 (충돌 시 시작 도구가 안내) |
| 파이프라인 시험 판정 API | `-Preview` 또는 serving profile, 기본 8082 |

8082의 `/suggest`는 모델 시험용이다. 채팅·대화·피드백 API가 있는 제품의 8000을 대체하지 않는다.
기존 `.env`에 `API_PORT=8000`을 지정했다면 8082로 바꾸거나 사용 가능한 별도 포트를 지정한다.
컨테이너 내부 API 포트는 8000을 유지한다. 실제 백엔드 reload 주소는 합의한 주소를 설정한다.
8082 시험 주소를 실제 백엔드 주소로 자동 등록하지 않는다.

## 아직 확인할 것

- 이 workspace에 실제 `backend/`, `frontend/` 코드가 없어 그 구현까지 검수하지 못했다.
- B3용 실제 모델 묶음, 담당자가 확인한 공식 10건/expected, CPU 검증이 필요하다.
- 문서에는 빈칸 10종의 이름 목록이 없다. 백엔드 `SLOT_NAMES`와 실제 답장 슬롯을 대조해야 한다.
  현재 `{숫자}` 등을 모델 변경 없이 임의 이름으로 치환하지 않는다.
- backend local/mlflow 연결·reload·모델 readiness는 제품 쪽에서 통합 검증해야 한다.
- 주소/토큰/품질 승인/공식 샘플을 문서만으로 확정하지 않는다. 준비용 모델은 자동 운영 배포하지 않는다.

[전달 폴더·교체 규격](../contracts/handoff.md) · [패키지 설치/판정](../reference/core.md)

## 검사 기록

Python 3.13에서 관련 검사 **28개 통과**: 소수점 기준 보존, 동점/거절 후보 계산,
시뮬레이션 CSV/JSON 저장, 포트·healthz/readyz, Kedro 모델 학습/모델 비교/보고서 저장,
recommend의 기준 override/후보/중복 답장 처리, 모델 교체 실패와 동시 요청.
학습 통합 검사에는 작은 합성 데이터와 가짜 BGE 벡터를 사용했다.
실제 BGE/공식 10건의 제품 통합·Windows Docker/GPU 실행은 별도 검증이 필요하다.
