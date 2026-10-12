# 진행 현황 · 인수인계 문서

> 마지막 갱신: 2026-10-12 (모델 로딩 구조, **ML 전달본 `bge_top5_lgbm_20261012_cpu` 연결 (샘플 10건 검증 통과, 운영 승인 전)**) · 이전: 2026-10-07 (DB 연결, 고객 목록 화면, ML 연결 합의 진행) · 작업 브랜치: **`BackEnd`** (백엔드·프론트엔드 모두 이 브랜치에서 작업)
>
> 다른 PC에서 이어서 작업할 때 이 문서부터 읽는다. 프로젝트 규칙은 루트 [`CLAUDE.md`](../CLAUDE.md), 단계별 작업 안내는 [`docs/prompts/`](prompts/README.md).
> ML 쪽 자료는 [`docs/meeting/`](meeting/) (회의 정리, 연결 합의서, 질문 목록)과 [`docs/답장도우미_모델_성능_비교_보고서.docx`](답장도우미_모델_성능_비교_보고서.docx). 진행 상황은 아래 5장.

---

## ⚠️ 먼저 알아야 할 것: 임시 구현 (반드시 나중에 교체)

**ML 모델이 아직 완성되지 않았고 배포 구성 전이라, 아래 부분은 "자리만 맞춘 임시 구현"이다.**
API 주소와 응답 형식은 확정본이므로 프론트엔드는 그대로 두고, **백엔드 안쪽만 교체**하면 된다.
교체할 때 함수 이름·인자·반환 형식은 유지한다.

| # | 항목 | 지금 (임시) | 반드시 바꿀 것 | 위치 | 코드 표시 |
|---|---|---|---|---|---|
| 2 | **캐시 판정** | **`local` = ML 전달본 `bge_top5_lgbm_20261012_cpu`** (10-12, 5-4 ③). 샘플 10건 검증 통과, 단 ML 쪽 운영 승인 전 (`production_approved=false`). `mlflow` 없음. `none`/`mock`도 그대로 | 운영 승인된 묶음으로 교체, `mlflow` 방식. mock은 개발·테스트용으로 남김 | `backend/app/verifier.py` | `# TODO(ML팀 연결)` |
| 4 | **절감률·추정 절감액** | 계산하지 않음 (`/api/stats`의 `savings_rate`, `estimated_cost_without_cache_krw`, `estimated_savings_krw`가 `null`) | 기능 완성 후 계산식 확정 | `/api/stats` (`store.py`의 `stats()`) | |
| 6 | **docker-compose** | postgres만 (백엔드·프론트는 dev container에서 uvicorn·vite 직접 실행) | backend + postgres (+ mlflow) | 루트 `docker-compose.yml` | `# TODO(배포 단계)` |

- 이 표는 `CLAUDE.md`의 "임시 구현" 표와 같은 내용이다. **교체를 끝내면 두 곳 모두에서 해당 줄을 지운다.**
- 남은 임시 코드 찾기: `grep -rn "TODO(" backend/app frontend/src`
- **시뮬레이션 곡선·예시 문의**는 지금 쓰는 모델의 전달 폴더에서 읽는다 (10-12, 5-4 ①②). 모델이 없으면(none/mock) `backend/data/mock_*.csv`. 지금 곡선은 ML 쪽 **과거 GPU validation** 곡선이라 화면에 "실제 운영 성능과 다를 수 있음" 안내가 나온다.

**교체 전까지 생기는 현상 (버그 아님)**
- 캐시 적중 화면은 **`MODEL_SOURCE=mock`(가짜 판정기)**으로만 볼 수 있다. 가짜 판정기는 글자 비교라 대표 문의와 거의 같은 문장만 적중한다 (`backend/README.md` "가짜 판정기").

**⚠️ 지금 작업 PC 상태 (2026-10-07 확인)**
- 루트에 **`.env`가 없다** → `OPENAI_API_KEY`가 비어 있어 **목업 LLM(MockLLM)**으로 동작 중 (`GET /api/model`의 `llm_provider: "mock"`). 실제 OpenAI는 한 번도 호출되지 않았다.
- 그래서 화면·대시보드·DB에 기록된 **LLM 비용은 모두 가짜 토큰 수로 계산한 값**이다 (실제 청구 0원).
- 실제 키로 바꾸기 전에 가짜 비용 기록을 지울지 정한다 (8장). 지우는 방법은 `backend/README.md`의 "DB 초기화".

---

## 1. 다른 PC에서 시작하기

### 준비물
- Docker Desktop (실행 중이어야 함)
- VS Code + **Dev Containers** 확장 (`ms-vscode-remote.remote-containers`)
- OpenAI API 키 (없어도 됨 → 목업 답장으로 동작)

### 순서
```bash
git clone https://github.com/FL4TINA/SHI_proj2.git
cd SHI_proj2
git checkout BackEnd
```

1. VS Code로 폴더를 열고 `Ctrl+Shift+P` → **Dev Containers: Reopen in Container**
   - 처음에는 이미지 빌드로 몇 분 걸린다. `backend/requirements.txt`, `frontend/package.json` 패키지가 자동 설치된다.
   - 왼쪽 아래에 `Dev Container: semcache-dev`가 보이면 성공.
2. 루트에 `.env` 만들기 (**`.env`는 git에 올라가지 않으므로 PC마다 새로 만든다**)
   ```bash
   cp .env.example .env
   ```
   `OPENAI_API_KEY=` 뒤에 키를 붙여 넣는다 (따옴표·공백 없이). 비워 두면 목업 답장.
3. PostgreSQL 켜기: **Windows 터미널(PowerShell)**에서 저장소 루트로 가서 실행 (dev container 안에서는 docker 명령이 없다)
   ```bash
   docker compose up -d postgres
   ```
   `docker compose ps`에서 `healthy`가 보이면 준비 완료. 한 번 켜 두면 Docker Desktop과 함께 자동으로 켜진다.
   데이터는 Docker 볼륨(`pgdata`)에 저장되어 컨테이너를 다시 만들어도 남는다. **PC마다 DB가 따로**라 다른 PC의 대화 기록은 보이지 않는다.
4. 컨테이너 터미널 **2개**를 열어 각각 실행

   터미널 ① 백엔드 → http://localhost:8000/docs
   ```bash
   cd /workspace/backend
   uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
   ```
   요금 없이 확인하려면: `OPENAI_API_KEY= uvicorn app.main:app --reload --host 0.0.0.0 --port 8000`

   터미널 ② 프론트엔드 → **http://localhost:5173** (브라우저는 이 주소만 연다)
   ```bash
   cd /workspace/frontend
   npm run dev
   ```
5. 테스트
   ```bash
   cd /workspace/backend && pytest          # 백엔드 (실제 API 호출 없음, SQLite 메모리 DB 사용)
   cd /workspace/frontend && npm run lint   # 프론트 코드 검사 (oxlint)
   ```

---

## 2. 지금까지 한 것

| 단계 | 내용 | 상태 |
|---|---|---|
| 개발 환경 | dev container (Python 3.13 + Node.js 22), 포트 8000·5173 전달 | ✅ |
| B1 | 캐시 없는 챗봇: OpenAI 답장 + 목업, 토큰·비용(원) 계산, 문맥 필터, Verifier 자리 | ✅ |
| B1 나머지 | 피드백·다시 생성·판정 목록·통계 API | ✅ |
| F0 | Vite + React(JavaScript) 프로젝트, 버전 고정 | ✅ |
| F1 | 정적 채팅 화면 레이아웃 (좌: 대화, 우: 추천 카드, 상단: 업종) | ✅ |
| F2 | 입력·전송, 컴포넌트 3개 분리, 업종 상태 | ✅ |
| F3 | 백엔드 API 연결 (Vite 프록시), 로딩·에러 표시 | ✅ |
| F4 | 추천 카드 버튼 4개(사용·수정·다른 답장·거절), 빈칸 9종 색칠, 빈칸 남으면 전송 막기, 대조 예시 버튼 | ✅ |
| 로그 API | 처리 이력 로그 `GET /api/logs` (F5 로그 탭용) | ✅ |
| F5 | 탭 5개(채팅·대시보드·로그·시뮬레이션·설정), 대시보드(숫자 카드·최근 판정), 처리 이력 로그(필터·자동 새로고침) | ✅ (시뮬레이션·설정은 준비 중 안내) |
| **B1 DB** (10-07) | PostgreSQL 저장소 (`app` 스키마, 테이블 5개), 루트 docker-compose(postgres 18.6), `/readyz` DB 확인. 테스트는 기본 SQLite, 선택 PostgreSQL | ✅ |
| **ML 연결 합의** (10-07) | 모델 성능 비교 보고서 검토, 파이프라인 담당 합의서 검토 의견, 학습 담당 질문 목록 (5장) | 🔄 답변 대기 |
| **고객 목록 API** (10-07) | `GET /api/conversations`(고객 목록), `GET /api/conversations/{id}`(대화 + 처리 안 한 추천), 고객 이름 자동 부여(`고객 {id}`) | ✅ |
| **F5-3 고객 목록** (10-07) | 회의 의견 반영: 채팅 화면 왼쪽에 메신저식 고객 목록(최근 활동순, 답장 대기 표시, + 새 고객). 고객을 바꾸면 대화·처리 안 한 추천을 서버에서 불러옴. 좁은 화면은 위쪽 가로 줄 | ✅ |
| **B2-1** (10-08) | 백엔드: 가짜 판정기(`MODEL_SOURCE=mock`, 캐시 20개), `/api/simulation`(임시 곡선 46행)·`/api/examples`(업종별 예시 24개), 기준값 0.8175606002894978·`SIMILARITY_THRESHOLD` 제거, 빈칸 `{숫자}` 추가(10종), 같은 답장 합치기. 테스트 72개 | ✅ |
| **B2-2** (10-08) | 프론트엔드: `slots.js`에 `{숫자}` 추가(색칠·편집·전송 막기). 추천 답장 1개일 때 카드는 기존 코드로 동작 확인(선택 버튼 없이 표시, `template_1`로 기록) | ✅ |
| **F6-a** (10-08) | 설정 화면: 캐시 적중 기준값 슬라이더(0.50~0.95), "기본값으로", 기본값이 아니면 경고. 기준값은 Context(`threshold.js`·`ThresholdProvider.jsx`) 전역 상태로 모든 화면이 공유하고 메시지마다 함께 보냄. 기본값은 `/api/model`의 `default_threshold`, 고른 값은 브라우저(localStorage)에 저장 | ✅ |
| **F6-b** (10-08) | 시뮬레이션 화면: Recharts 선 그래프(처리 비율·정밀도, 기본값·지금 기준값 세로선), 기준값 슬라이더(설정과 같은 Context), 100건당 맞는/틀린 캐시·LLM 호출. 임시 데이터면 "임시 데이터" 표시. `recharts` 3.10.1·`react-is` 19.3.0 추가 | ✅ (임시 곡선) |
| **F6-c** (10-08) | 채팅 화면 예시 버튼: 고정 2개(금일/금요일) → `/api/examples`의 업종별 예시 (업종을 바꾸면 버튼도 바뀜, 불러오기 실패 시 버튼만 숨김) | ✅ |

### 화면에서 지금 되는 것 / 안 되는 것
- ✅ 메시지 전송 → AI 답장 초안, 비용, 응답 시간 표시
- ✅ 업종 선택이 답장 말투에 반영됨 (메시지마다 업종을 함께 보냄)
- ✅ 추천 카드 버튼 4개, 빈칸 색칠·편집, 대시보드, 처리 이력 로그
- ✅ 왼쪽 고객 목록: 고객별 대화 전환, 새로고침해도 대화·처리 안 한 추천이 남음 (고객 메시지는 시연용으로 사장님 화면 입력창에 직접 입력)
- ✅ 좁은 화면(휴대폰)에서도 탭·표가 깨지지 않음 (탭 줄은 가로 스크롤)
- ❌ 시뮬레이션 그래프, 설정(기준값) → F6
- ❌ 캐시 적중 화면(답장 2개 고르기, 유사도·확률 값) → B2(가짜 판정기) 후 `MODEL_SOURCE=mock`으로 보임, 실제 모델은 B3 후
- ❌ 실제 OpenAI 답장 → 이 PC에 `.env`가 없어 목업 답장 (위 "지금 작업 PC 상태")

---

## 3. 구조

```
SHI_proj2/
├─ .devcontainer/        개발 컨테이너 (Dockerfile, devcontainer.json)
├─ backend/              FastAPI → backend/README.md
│  ├─ app/
│  │  ├─ main.py         API 라우터
│  │  ├─ settings.py     루트 .env 읽기
│  │  ├─ llm.py          LLMClient (OpenAILLM / MockLLM), 비용 계산
│  │  ├─ prompts.py      답장 프롬프트 ({날짜} 빈칸 보존)
│  │  ├─ verifier.py     캐시 판정 인터페이스      ⚠️ 임시: NoCacheVerifier / MockVerifier
│  │  ├─ pipeline.py     문맥 필터 → 판정 → LLM → 기록
│  │  ├─ db.py           PostgreSQL 테이블 정의·연결
│  │  └─ store.py        저장/조회 (db.py 테이블 사용)
│  ├─ data/              가짜 판정기·화면용 임시 CSV   ⚠️ 임시
│  └─ tests/             pytest 72개 (실제 API 호출 없음, 기본 SQLite)
├─ frontend/             React + Vite
│  ├─ vite.config.js     /api → localhost:8000 프록시, 파일 감시 polling
│  └─ src/
│     ├─ App.jsx         현재 탭, 업종·대화·추천 결과·기다리는 상태를 가진 부모
│     ├─ api.js          백엔드 호출 모음 (fetch)
│     ├─ slots.js        빈칸 9종 정규식 (백엔드 SLOT_NAMES와 같은 목록)
│     ├─ format.js       시각·점수·원화·버튼 이름 표시 형식
│     ├─ components/     TabBar, CategorySelect, CustomerList, ChatPanel, SuggestionCard, SlotText
│     └─ pages/          DashboardPage, LogPage, PlaceholderPage(시뮬레이션·설정 자리)
├─ docs/
│  ├─ PROGRESS.md        이 문서
│  ├─ ARCHITECTURE.md    프로그램 구조와 흐름 (그림·흐름·테이블·API 한눈에)
│  ├─ meeting/           회의 정리·ML 연결 합의 문서 (5장 표)
│  ├─ prompts/           단계별 작업 안내 (B1~B4, F0~F7)
│  └─ 답장도우미_모델_성능_비교_보고서.docx   학습 담당 보고서 (10-07)
├─ docker-compose.yml    개발용 PostgreSQL
├─ CLAUDE.md             프로젝트 규칙 (임시 구현 표 포함)
├─ .env.example          환경 변수 틀
└─ README.md
```

### 요청 흐름
```
브라우저(5173) ─/api/...─▶ Vite 프록시 ─▶ FastAPI(8000)
                                          ├─ 문맥 필터 ("네", "그거요" 등은 캐시 건너뜀)
                                          ├─ Verifier (⚠️ 지금은 항상 미적중)
                                          ├─ 미적중 → OpenAI (키 없으면 MockLLM)
                                          └─ 판정 기록 → PostgreSQL (docker-compose)
```

---

## 4. 백엔드 API (확정 형식)

| 메서드 | 경로 | 설명 |
|---|---|---|
| POST | `/api/conversations` | `{category?, customer_name?}` → `{conversation_id, customer_name}` (이름 없으면 `고객 {id}`) |
| GET | `/api/conversations` | 고객 목록 (최근 활동순, `waiting` = 답장 대기) |
| GET | `/api/conversations/{id}` | 대화 하나: 메시지 전체 + `pending`(처리 안 한 추천) |
| POST | `/api/conversations/{id}/messages` | `{text, category, threshold?}` → 답장 초안 (`decision_id`, `source`, `suggestions`, `cost_krw` …) |
| POST | `/api/decisions/{id}/feedback` | `{action, final_text?}` · action: `template_1`/`template_2`(캐시 답장), `llm`, `edited`, `reject`. reject가 아니면 `final_text`가 사장님 답장으로 대화 기록에 들어감 |
| POST | `/api/decisions/{id}/regenerate` | 다른 답장(AI). 메시지 API와 같은 형식, 새 `decision_id` |
| GET | `/api/decisions?limit=20` | 최근 판정 목록 (피드백 포함) |
| GET | `/api/stats` | 메시지·캐시 적중·LLM 호출·다시 생성·피드백 수, 실제 비용 (절감률은 ⚠️ null) |
| GET | `/api/logs?limit=100&type=` | 처리 이력 로그 (최신순). type: `conversation` `message` `decision` `llm_call` `regenerate` `feedback` `model_reload` `error` |
| GET | `/api/simulation` | 기준값별 처리 비율·정밀도 곡선 `{source, model_version, evaluated_on, default_threshold, rows}`. 실제 모델이면 그 모델의 곡선(`source: model`), 아니면 임시(`mock`) |
| GET | `/api/examples?category=` | 예시 문의 `[{category, text, expected}]`. 실제 모델이면 그 모델의 예시 70건(14업종×5), 아니면 가짜 판정기 기준 임시 24건 |
| GET | `/api/categories` | 업종 14개 (AI-Hub 데이터 기준) |
| GET | `/api/model` | `status`(loading/failed/ready/reloading), 판정 방식, 모델 이름·버전·`bundle_version`·임베딩 revision·`core_version`·`loaded_at`, 기본 기준값, LLM 제공자·모델 (키가 인식됐는지 확인할 때 `llm_provider` 확인) |
| GET | `/healthz`, `/readyz` | 상태 확인. `/readyz`는 DB가 꺼졌거나 처음 모델 로딩 전·실패면 503 (교체 중에는 200) |
| POST | `/admin/reload` | 모델 교체 (관리자 전용, `Authorization: Bearer <MODEL_ADMIN_TOKEN>`, `{version?}`). 200 교체 / 422 실패·기존 모델 유지 / 409 교체 중 / 401 토큰. 화면 프록시는 `/api`만 넘기므로 화면에서는 못 부름 |

오류 코드: 404(없는 대화·판정), 422(입력 오류, 버튼과 판정 불일치), 409(피드백 중복), 502(LLM 호출 실패), 503(판정 모델을 아직 못 불러옴).
자세한 예시는 [`backend/README.md`](../backend/README.md).

---

## 5. 다음 할 일

### 5-1. 작업 순서

| 순서 | 작업 | ML 필요 | 비고 |
|---|---|---|---|
| 1 | ~~B2 가짜 판정기 (B2-1 백엔드, B2-2 프론트엔드)~~ | 불필요 | ✅ 10-08 완료. 다음은 F6-a |
| 2 | ~~F6-a 설정 화면 (기준값 전역 상태, Context)~~ | 불필요 | ✅ 10-08 완료. 다음은 F6-b |
| 3 | ~~F6-b 시뮬레이션 그래프 (Recharts)~~ | 데이터만 | ✅ 10-08 완료. 10-12 ML 파이프라인 곡선으로 교체 (5-4 ①, 파이프라인 완성 후 재교체 가능) |
| 4 | 절감률 계산식 → 임시 구현 표 4번 | 불필요 | B2로 캐시 적중이 생기면 계산 가능 |
| 5 | ~~모델 로딩 구조: `/readyz` 503, `/admin/reload`(토큰), `/api/model` 필드 추가~~ | 불필요 | ✅ 10-12 완료 (가짜 판정기로 테스트). 사용법은 `backend/README.md` "모델 교체" |
| 6 | **B3 실제 모델 연결** → 임시 구현 표 2번 | ✅ 필요 | 🔄 10-12 ML 전달본 연결·샘플 검증 통과 (5-4 ③). 남은 것: 운영 승인, `mlflow` 방식 |
| 7 | F7 빌드·nginx, B4 쿠버네티스 | 거의 불필요 | 모델 파일 볼륨·startupProbe·메모리 한도 추가 |

### 5-2. ML 연결 진행 상황 (2026-10-08 갱신)

ML 쪽은 **학습 담당**(임베딩·캐시·분류기)과 **파이프라인 담당**(MLflow·배포·재학습)이 나뉘어 있다.

| 문서 | 내용 | 상태 |
|---|---|---|
| [`meeting/2026-10-06_스택_아키텍처.md`](meeting/2026-10-06_스택_아키텍처.md) | 10-06 회의: 스택·흐름·결정 사항 | 일부 내용이 아래 보고서로 바뀜 |
| [`답장도우미_모델_성능_비교_보고서.docx`](답장도우미_모델_성능_비교_보고서.docx) | 학습 담당: 임베딩 4종 × 분류기 4종 비교, BGE + LightGBM 선정 | 검토 완료 |
| [`meeting/ML 모델-백엔드 연결 합의서.md`](meeting/ML%20모델-백엔드%20연결%20합의서.md) | 파이프라인 담당: 전달 폴더, meta.json, 무중단 교체, MLflow 상태, rollback | 받음 |
| [`meeting/ML_연결_합의서_검토의견_파이프라인.md`](meeting/ML_연결_합의서_검토의견_파이프라인.md) | 위 합의서에 대한 서비스 서버 쪽 회신 (수용 6 / 꼭 고칠 것 3 / 맞출 것 4 / 정할 것 10, API 구체안) | 답변 받음 (P-01~P-12) |
| [`meeting/ML_연결_합의_모델.md`](meeting/ML_연결_합의_모델.md) | 학습 담당에게 보내는 질문 목록 (서비스 구성, 판정 함수 형식, 판정 패키지, 캐시 데이터, CPU 임베딩, 버전, 검증 샘플, 화면용 데이터) | 답변 받음 (L-01~L-19) |
| [`meeting/작업 취합 파일.md`](meeting/작업%20취합%20파일.md) | ML 쪽이 위 두 문서를 자기 저장소 작업 기준에 반영한 적용본. **접수 확인이며 답변은 아님** (빈 답변 칸 그대로). 새로 알게 된 것: 기존 GPU 실험 torch 2.6.0+cu126. 링크는 ML 저장소 기준이라 여기서는 일부 깨짐 | 받음 (10-07) |
| [`meeting/ML_답변_요청.md`](meeting/ML_답변_요청.md) | 남은 질문을 한 파일로 모은 답변 요청서. ML 쪽이 **답변 md 파일**을 만들어 보내도록 요청 | 전달함 |
| [`meeting/ML_답변_2026-10-07.md`](meeting/ML_답변_2026-10-07.md) | **31개 질문 전부 답변**: 확정 5 / 제안 수용 13 / 수정 제안 8 / 미정 10. ML 쪽 AI(Codex)가 ML 저장소(`SemanticCache` 브랜치) 코드·산출물을 확인해 정리한 **답변안** — 팀원의 사람 확인 전. 첨부 3개(곡선 CSV·근거 JSON·pip freeze)는 이 저장소에 없음 | 받음 (10-08), 반영 중 |

**ML 답변으로 정해진 것 (회의 10-06 대비)** — `CLAUDE.md` "결정 사항"에 반영함

| 항목 | 회의(10-06) | 지금 (ML 답변 10-07) |
|---|---|---|
| 판정 구조 | 유사도 ≥ 0.8 → LightGBM 확률 ≥ 0.76 | 정책 1개(`all`): 가장 가까운 캐시 + LightGBM. **유사도 필터 없음**, CatBoost·재랭커 없음 (L-01·02·04) |
| 기준값 | 0.76 | **0.8175606002894978** (validation 선정, 반올림 금지). `thresholds.json` 한 곳에만 (L-03, P-02) |
| 요청별 기준값 | — | 그 요청의 `all` 정책에만 적용. 기본값이 아니면 정밀도 95%가 자동으로 성립하지 않음 (L-05) |
| 캐시 | 729개 | **658개**, 13컬럼. 컬럼 이름은 전달할 때 서비스 이름으로 바꿈 (`cluster`→`cluster_id`, `rep_text`→`rep_question`, `reply1/2`→`template_1/2`) (L-07) |
| 답장 틀 빈칸 | 9종 | **`{숫자}`가 391번** 나옴 → 서비스 쪽에서 **10번째 빈칸으로 지원**하기로 함 (L-08, 코드는 B2) |
| 답장 틀 개수 | 2개 | 1개뿐인 캐시 1개(546번), 두 답장이 같은 캐시 7개 → 서비스 서버가 같은 답장을 합치고 화면은 1개도 정상 표시 (L-08, 코드는 B2) |
| cluster id | — | 정수 0~657, `(model_version, cluster_id)`로 식별 (L-10) |
| 임베딩 | — | bge-m3 revision `5617a9f6…`, CLS, 접두사 없음, 128토큰, L2 정규화 (L-12) |
| 성능 (전체 문의) | 처리 18.8% | validation 정밀도 0.9500·처리 비율 0.2701·AP 0.9028 / test 0.9500·0.2700 (95% 보장은 못함, P-03·P-11) |
| Python·버전 | 학습 3.10 | **3.13.16**, torch **2.12.0+cpu** 후보, transformers 5.18.0, tokenizers 0.23.2, LightGBM 4.7.0, pyarrow 25.0.1 (L-15, 최종 고정은 CPU 검증 후) |
| 판정 모델 파일 | `.pkl` | `verifier_lgbm.txt`. 내보낼 때 **최적 496 iteration**까지만 저장해야 함 (P-01) |
| 판정 패키지 | — | `semcache_core`를 버전 고정 wheel로 제공하는 안. **아직 없음** (L-06) |
| 모델 파일 가져오기 | — | `local`: 파이프라인이 폴더 전달 / `mlflow`: 서비스 서버가 지정 버전 다운로드 (P-04) |
| reload·승격 | — | 동기 reload 200/422/409/401 수용. 타임아웃 180초는 실측 후 확정, 배포 잠금·버전 재확인·실패 복구 추가 (P-05·07·08) |

**B3(실제 모델 연결) 전에 남은 것** — 모두 ML 쪽 작업 (답변 맨 끝 "실제 연결 전 남은 항목")
1. `semcache_core` 패키지 제공, 특징·모델 버전 호환 검증 (L-06)
2. 전달용 캐시 컬럼 변환, 답장 틀 문제 처리 (L-07·08)
3. CPU FP32 질의와 기존 캐시의 적중·cluster 일치 확인, CPU 시간·메모리 실측 (L-13·14)
4. 496 iteration `.txt`와 기준값·해시를 담은 전달 묶음 만들기 (P-01)
5. 샘플 10건·`expected.json` (L-16)
6. MLflow 주소·인증·저장 위치, 품질 기준, 승격·rollback 절차 (P-09·11·08)

**ML 쪽에 다시 요청할 것**
- 첨부 3개를 이 저장소로 보내 주기: `validation_threshold_curve_all_2026-10-07.csv`(F6 시뮬레이션에 바로 쓸 실제 곡선, 46행), `ML_답변_근거_2026-10-07.json`, `pip_freeze_audit_cpu_2026-10-07.txt`
  - 곡선 CSV는 10-12에 이 저장소 `ml-pipeline/` 실행 결과로 대신 채웠다 (5-4 ①). 파이프라인이 완성되면 그 결과로 다시 받는다.
- "제안 수용"·"수정 제안" 항목을 팀원이 직접 확인해 주기 (답변 8행: 담당자 승인을 확인한 문서가 아님)

### 5-4. 교체 체크리스트 (임시 → 실제, 받는 대로 처리)

코드에서 찾기: `grep -rn "TODO(ML팀 연결)" backend/app frontend/src`

**① 시뮬레이션 곡선** — ✅ 2026-10-12 (D-2) 지금 모델의 전달 폴더에서 읽음
- `local` 모델이면 `MODEL_DIR/<버전>/validation/threshold_curve.csv` (46행, 0.88 행 있음). 응답 `source: "model"`, `model_version`, `evaluated_on`
- 지금 곡선은 `evaluated_on=historical_validation_GPU_FP16` (과거 GPU validation, margin 0.10 고정). ML 쪽 요청대로 "CPU 운영 성능"으로 보이지 않게 화면에 안내 문구를 띄운다
- 모델이 없거나(none/mock) 파일이 없으면 `backend/data/mock_simulation.csv` (`source: "mock"`, "임시 데이터" 표시)
- `/admin/reload`로 모델을 바꾸면 곡선도 함께 바뀐다. 따로 복사할 파일 없음
- 이전 기록: 10-12 오전에는 `ml-pipeline/` 테스트 실행(작업 `344a3e7e…`)의 곡선을 `backend/data/validation_threshold_curve_all.csv`로 복사해 썼다. 그 모델을 더 쓰지 않아 D-2에서 파일을 지웠다

**② 업종별 예시 문의** — ✅ 2026-10-12 (D-2) 지금 모델의 전달 폴더에서 읽음
- `local` 모델이면 `validation/category_examples.csv` (14업종 × 5 = 70건). `expected`는 그 모델의 실제 판정 결과 JSON에서 hit/miss만 꺼낸다
- 70건 중 적중은 18건뿐이고, 가구인테리어·병원·음식점·의류·패션은 5건 모두 미적중이다 (validation 문의에서 뽑은 것이라 시연용 문장이 아님). 시연용 예시가 필요하면 ML 쪽에 업종별 적중 예시를 요청한다
- 모델이 없으면 `backend/data/mock_examples.csv` (가짜 판정기 기준 24건, `test_examples_match_mock_verifier`가 확인)

**③ 실제 모델(`semcache_core` + 전달 폴더)** — 🔄 2026-10-12 **ML 전달본으로 교체 완료** (D-1)

지금 연결된 것 (D-1, 10-12 오후)
- 전달본: `ml-pipeline/ML-model/reply_helper_ml_20261012/` (Git 제외, 2.2GB) → `bundle/`을 `ml-pipeline/data/10_delivery/bge_top5_lgbm_20261012_cpu/`로 복사. 판정 패키지 `semcache_core` **1.0.0** (전달본 `wheels/`), BGE 가중치는 묶음 안 `encoder/`
- 판정: 가까운 캐시 5개 → LightGBM 재판정(특징 43개) → 확률 ≥ **0.88** 그리고 다른 의도 점수 차이 ≥ **0.10**. 캐시 **595개**
- `MODEL_REQUIRE_READY=true`: 로딩·교체 때 샘플 10건 검증. **Linux(dev container)에서도 통과** (Windows 기대값과 최대 차이 1.2e-7, 허용 1e-6)
- 측정 (dev container CPU): 로딩+검증 약 18초, 판정 약 0.12초. 같은 encoder fingerprint면 교체 때 BGE를 다시 읽지 않고 공유
- 라이브러리: torch 2.12.0+cpu, transformers 5.18.0 (아래 개발용 묶음의 0.3.1은 이 환경에서 더는 읽을 수 없다)
- ML 쪽 운영 승인 전: `quality_gate.json` `production_approved=false` (사람 독립 평가, CPU 전체 품질, 대상 서버 검증 남음)
- ML 쪽에 전달할 것: ① 전달본 `verify_bundle.py` 버그 — 함수 안 변수 `concurrent`가 모듈 이름을 가려 동시 호출 검사 줄에서 항상 `UnboundLocalError` (샘플 검증은 그 전에 통과) ② 답장 품질 — "금요일 발송 가능한가요?" → "주문하신 건은 금일 출고됩니다" (샘플에서 accepted)
- 시뮬레이션 곡선·예시 (D-2, 10-12): 같은 전달 폴더의 `validation/`에서 읽는다 (5-4 ①②)
- 응답에 `reason`(accepted/below_threshold/ambiguous_intent/too_short/no_template)이 있지만 아직 화면·DB에 넘기지 않는다

이전 개발용 묶음 (10-12 오전, 지금은 쓰지 않음)
- 묶음: `ml-pipeline/data/10_delivery/run-2ac7f095481043bbb4556f868cdc3c58/` (Git에 없음). ML 파이프라인이 MLflow 기록 때 자동으로 만든 전달 폴더(`data/09_tracking/artifacts/1/models/m-b5069abb…/artifacts/artifacts/handoff/`)를 복사함. 시뮬레이션 곡선(①)과 같은 학습 결과
- 캐시 **599개** (ML 답변의 658개와 다름), 기준값 `0.8311920762062073` (이제 `/api/model`·메시지·시뮬레이션의 기본 기준값은 `.env`가 아니라 이 값), LightGBM 867 iteration, 판정 패키지 `semcache_core` 0.3.1 (`ml-pipeline/dist/` wheel)
- `meta.json`의 `readiness.deployable=false` (샘플 10건 검증 없음) → `MODEL_REQUIRE_READY=false`로 읽는 **개발용**. ML 팀원이 확인한 정식 묶음이 아니다. **파이프라인이 완성되면 정식 묶음으로 교체**한다 (폴더를 `10_delivery/`에 넣고 `.env`의 `MODEL_VERSION` 변경 또는 `/admin/reload`)
- 측정 (dev container CPU): 서버 시작~`/readyz` 200 약 8초, 메시지 판정 약 0.2초, 메모리 2~3GB 추가
- 확인한 것: 같은 답장 합치기·답장 1개는 패키지가 처리. 답장 틀 내용이 문의와 어긋나는 경우가 있다 (예: "오늘 주문하면 언제 받나요?" → "어제 출고되었습니다…"). 데이터·캐시 품질 문제라 ML 쪽에 전달할 것

남은 것
- ~~`verifier.py`에 `local` 판정기~~ → 10-12 완료. `mlflow`는 MLflow 주소·인증이 정해지면 추가.
- ~~기본 기준값을 `thresholds.json`에서~~ → 10-12 완료 (`LocalVerifier.default_threshold`).
- ~~`/readyz`·`/admin/reload`~~ → 10-12 완료. 샘플 10건 검증은 정식 묶음을 받으면 `MODEL_REQUIRE_READY=true`로 켠다 (`semcache_core.load()`가 로딩 때 검증, 실패하면 reload 422로 기존 모델 유지).
- `VerifyResult.policy`를 판정 기록(DB)·응답에 넣을지 결정 (DB 칸 추가 시 `backend/README.md` "DB 변경 기록"에 SQL 추가).

**④ 빌드·배포(F7)에서 볼 것**: `npm run build`가 "500KB보다 큰 파일" 경고를 낸다 (Recharts 추가 때문). 동작에는 문제없고, F7에서 화면별로 나눠 불러오기(code splitting) 여부를 정한다.

### 5-3. B2 가짜 판정기 (완료)

원래 ML 팀원 담당이었으나 **서비스 서버 쪽에서 직접** 했다. ML 연결 후에도 지우지 않고 개발·테스트용으로 남긴다 (`MODEL_SOURCE=mock`). 자세한 동작은 `backend/README.md` "가짜 판정기".

**B2-1 백엔드 (2026-10-08 완료)**
- `MockVerifier`: 가장 가까운 캐시(글자 비교) → 적중 확률(시점 단어·숫자가 다르면 ×0.6) → 확률 ≥ 기준값. 유사도 필터 없음, 결과에 `policy: "all"`.
- 가짜 캐시 20개에 ML 답변 L-08의 문제 사례를 일부러 넣음: `{숫자}` 빈칸(11·12번), 답장 1개(12번), 같은 답장 2개(13번).
- `pipeline.py`의 `unique_templates()`: 같은 답장은 하나로, 빈 답장은 빼고 추천. 적중이어도 답장 틀이 없으면 LLM으로.
- 빈칸 `{숫자}` 추가 (`SLOT_NAMES` 10종, LLM 프롬프트에도 들어감). 기준값 0.8175606002894978, `SIMILARITY_THRESHOLD` 제거.
- `.env.example`의 `MODEL_SOURCE` 예시 값을 `mock`으로 바꿈 (코드 기본값은 `none`). `MODEL_SOURCE=`처럼 비우면 `none`.
- `VerifyResult.policy`는 아직 DB·응답에 저장하지 않는다 (B3에서 판정 기록 칸 추가 검토).

**B2-2 프론트엔드 (2026-10-08 완료)**
- `frontend/src/slots.js`에 `{숫자}` 추가 → 색칠·편집·"빈칸 남으면 전송 막기"가 `{숫자}`에도 동작.
- 추천 답장이 1개인 캐시 적중(예: "샘플 받을 수 있나요?", "복용 방법 알려주세요")에서 카드·버튼이 맞게 보이는지 점검하고 필요하면 수정.
- 예시 버튼을 `/api/examples`로 바꾸는 일은 F6에서.

---

## 6. 알아둘 점

- **OpenAI 요금**: `.env`에 키가 있으면 메시지·다시 생성마다 실제 호출(1건 약 1~2원). 확인용으로는 `OPENAI_API_KEY=`를 앞에 붙여 목업으로 띄운다.
- **지금 어떤 LLM이 도는지 확인**: http://localhost:8000/api/model 의 `llm_provider` (`openai` / `mock`). `.env`가 없거나 키가 비면 `mock`이고, 화면의 비용도 가짜 값이다.
- **`.env`를 바꾼 뒤에는 백엔드를 다시 켠다**: `--reload`는 `.py` 파일 변경만 감지한다.
- **DB 구조 변경(다른 PC)**: 이미 DB를 만든 PC는 `backend/README.md`의 "DB 변경 기록" SQL을 실행한다 (2026-10-07 `customer_name` 추가).
- **포트 충돌**: 백엔드(8000)·프론트(5173)가 이미 떠 있는데 하나 더 띄우면 실패하거나(백엔드) 다른 포트로 뜬다(프론트 5174). 터미널을 확인하고 하나만 띄운다.
- **개발 모드에서 effect가 두 번 실행됨**: React StrictMode 때문. 화면을 열 때 고객 목록을 불러오는 effect는 앞쪽 실행 결과를 버리므로(`ignore`) 고객이 두 명 만들어지지 않는다.
- **파일 저장 후 화면 자동 반영**: Windows 폴더를 컨테이너에 연결해서 `vite.config.js`에 `usePolling`을 켜 둠. 저장소를 WSL 안으로 옮기면 더 빠르다.
- **코드 검사 도구**: Vite 템플릿이 **oxlint**를 쓴다. devcontainer에 설치되는 ESLint 확장은 이 프로젝트에서 동작하지 않는다 (기능상 문제 없음).
- **버전 고정**: `requirements.txt`, `package.json` 모두 정확한 버전(`==`, `^` 없음). 패키지를 추가할 때도 고정한다.
- **openai SDK 3.x**: `chat.completions` + `response_format={"type": "json_object"}` 방식 사용 (설치 후 확인함).
- **`.env`는 절대 커밋하지 않는다** (`.gitignore`에 포함됨).
- **DB는 모든 접속자가 공유한다**: 대시보드·로그에 모든 사람의 대화가 섞여 보인다 (사용자 구분은 아직 없음).
- **DB 초기화·직접 보기**: `backend/README.md`의 "DB 직접 보기", "DB 초기화". 테이블 구조를 바꾸면 `app` 스키마를 지우고 백엔드를 다시 켠다 (서버는 이미 있는 테이블을 고치지 않는다).
- **백엔드가 "PostgreSQL에 연결할 수 없습니다"로 시작하지 않으면**: Windows 터미널에서 `docker compose ps`로 postgres가 켜져 있는지 확인한다.
- **확인용 서버는 따로 띄운다**: 실제 키로 켜 둔 서버(8000·5173)를 건드리지 않으려면, 목업 백엔드를 다른 포트(예: 8010)에 `OPENAI_API_KEY=`로 띄우고 테스트용 Vite 설정으로 프록시를 그쪽에 연결해 확인한다. 끝나면 **포트 번호로 골라서** 끈다 (이름으로 일괄 종료하면 켜 둔 서버까지 꺼진다).

---

## 7. 웹으로 공유하는 방법 (아직 안 함)

| | A. 내 PC를 잠깐 공개 (터널) | B. 인터넷 서버에 배포 |
|---|---|---|
| 링크 | VS Code 포트 공개(`…devtunnels.ms`) 또는 Cloudflare 임시 터널 | Render 등 고정 주소 |
| 유지 | 내 PC·VS Code·컨테이너가 켜져 있는 동안만 | 항상 (무료 플랜은 잠들었다 깨어남) |
| 준비 | `vite.config.js`에 외부 주소 허용(`allowedHosts`) 한 줄 → VS Code **포트** 탭에서 5173을 **공용(Public)**으로 | 빌드 결과를 FastAPI가 같이 서빙 + 배포용 Dockerfile (F7을 앞당김) |

공개 전에 정할 것:
- **OpenAI 요금 보호**: 링크를 가진 누구나 호출할 수 있다 → 목업(`OPENAI_API_KEY=`)으로 공개하거나, OpenAI 대시보드에 월 사용 한도를 낮게 걸고 믿을 만한 사람에게만 공유
- 백엔드(8000)는 공개하지 않아도 된다 (화면 5173이 프록시로 대신 부름)

---

## 8. 다음에 정할 것

- [x] **DB 담당**: 백엔드 담당이 진행 (2026-10-07, Docker PostgreSQL)
- [x] **고객 목록**: 고객 메시지는 시연용으로 사장님 화면에 직접 입력(A안), 고객 이름은 자동(`고객 {id}`) (2026-10-07)
- [x] **B2 담당**: 서비스 서버(백엔드 담당)가 직접 (2026-10-07)
- [x] **Kedro는 ML 쪽이 사용** (2026-10-08): 학습·모델 묶음 만들기용. 백엔드는 Kedro를 모르고, 결과물(판정 패키지 + `shi-semantic-cache/` 폴더 또는 MLflow 등록 모델)만 받는다
- [x] **ML 코드 합치기 계획** (2026-10-08): ML 학습과 파이프라인이 합쳐지면 새 브랜치에서 이 저장소로 전부 머지한다 (`backend/`, `frontend/`, `ml-pipeline/` 나란히). **MLflow도 이 PC에서 돌린다** → 백엔드는 `http://host.docker.internal:5000`으로 접속
- [x] **데이터 전달** (2026-10-08): ML 쪽 `data/`·`mlruns/`는 `.gitignore`로 Git에 오지 않는다 (용량·데이터 권리). 모델 묶음(`data/10_delivery/<버전>/`)·곡선 CSV(`data/08_reporting/backend/validation_threshold_curve_all.csv`) 등은 **드라이브로 옮겨** 같은 경로에 둔다
- [x] **Airflow 사용 안 함** (2026-10-08): 재학습·모델 교체는 수동. 파이프라인 담당이 스크립트·curl로 `/admin/reload` 호출 (ML 답변 P-12의 "처음에는 수동 재학습"과 같음)
- [x] **ML 문서 전달·답변**: 답변 요청서 → `ML_답변_2026-10-07.md` 받음 (10-08). `{숫자}`는 10번째 빈칸으로 지원하기로 함
- [ ] **ML 답변 후속**: 첨부 3개 받기, 팀원의 사람 확인 받기 (5-2)
- [x] **`.env.example`의 `MODEL_SOURCE` 예시 값**: `mock`으로 변경 (B2-1, 10-08). 코드 기본값은 `none`
- [ ] **실제 OpenAI 키 사용 시점**과, 그 전에 가짜 비용이 섞인 DB 기록을 지울지
- [ ] **웹 공유**: A(터널) / B(배포), 요금 처리(목업 / 실제 키 + 사용 한도)
- [ ] (나중에) 시연용 고객 불러오기 버튼(고객 목록 B안), 고객 이름 바꾸기

---

## 9. 작업 기록 (`BackEnd` 브랜치 커밋 순서)

| 커밋 | 내용 |
|---|---|
| `1cb083c` 기반작업 | 프로젝트 문서(CLAUDE.md, 단계 안내), dev container, `.gitignore`, `.env.example` |
| `32e52db` 중간 업데이트 | dev container를 Python 3.13으로 변경, B1 백엔드(LLM 답장·목업·비용 계산·테스트) |
| `f8ad808` 파일 정리 | 단계 안내를 `docs/prompts/`로 이동, 중복 파일 제거, README |
| `32d9664` F0 | Vite + React 프로젝트, 버전 고정 |
| `61d073d` F1 | 정적 채팅 화면 |
| `2135212` F2 | 입력·전송, 컴포넌트 분리, 업종 상태 |
| `53c8b05` F3 | 백엔드 연결(프록시), 피드백·다시 생성·통계 API(메모리), 인수인계 문서 |
| `238ae42` 일부 수정 | 회의 결정 반영: 업종 14개, 개체명 9종, 판정 기준값 2단계(0.8/0.76), 회의 정리 문서 |
| `7e2bc6b` F4 | 추천 카드 버튼 4개, 빈칸 색칠·편집, 대조 예시 |
| `568b8a1` F5-1 | 처리 이력 로그 API `/api/logs` (메모리) |
| `5a0786f` F5-2 | 탭 5개, 대시보드, 로그 화면, 준비 중 페이지 |
| `303c9b0` 대시보드 탭 오류 수정 | 좁은 화면에서 탭 글자가 쪼개지던 문제 (탭 줄 가로 스크롤) |
| `3f45e51` 1006 마무리 md 업로드 | 10-06 작업 문서 정리 |
| `7cfc6a0` 도커 <> 깃허브 간 차이 없앰 | `.gitattributes` 추가 |
| `ed492fc` B1 DB추가 | PostgreSQL 저장소(SQLAlchemy 2.1.3, psycopg 3.3.6), `docker-compose.yml`, 테스트 SQLite/PostgreSQL, 문서 |
| `7c2f416` 미팅 | 성능 비교 보고서(docx), 파이프라인 담당 합의서, 검토 의견, 학습 담당 질문 목록 |
| `b953417` EX-1 | 고객 목록 API (`GET /api/conversations`, `GET /api/conversations/{id}`), `customer_name` |
| `2d1ebd0` EX-2 | 고객 목록 화면 (`CustomerList`, 고객별 대화 불러오기, 3단 배치) |

참고: 중간에 다른 프로젝트의 HAPT 데이터(80MB)가 실수로 커밋·푸시되어, 로컬 reset + 강제 푸시로 원격 기록에서 제거했다. 터미널 푸시가 "Repository not found"로 실패하면 Windows 자격 증명 관리자의 `git:https://github.com` 항목을 지우고 다시 로그인한다.
