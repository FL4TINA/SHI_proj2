# 진행 현황 · 인수인계 문서

> 마지막 갱신: 2026-10-07 (F5 + DB 연결 완료) · 작업 브랜치: **`BackEnd`** (백엔드·프론트엔드 모두 이 브랜치에서 작업)
>
> 다른 PC에서 이어서 작업할 때 이 문서부터 읽는다. 프로젝트 규칙은 루트 [`CLAUDE.md`](../CLAUDE.md), 단계별 작업 안내는 [`docs/prompts/`](prompts/README.md),
> ML 팀원 시스템과 회의 결정 사항은 [`docs/meeting/2026-10-06_스택_아키텍처.md`](meeting/2026-10-06_스택_아키텍처.md).

---

## ⚠️ 먼저 알아야 할 것: 임시 구현 (반드시 나중에 교체)

**ML 모델이 아직 완성되지 않았고 배포 구성 전이라, 아래 부분은 "자리만 맞춘 임시 구현"이다.**
API 주소와 응답 형식은 확정본이므로 프론트엔드는 그대로 두고, **백엔드 안쪽만 교체**하면 된다.
교체할 때 함수 이름·인자·반환 형식은 유지한다.

| # | 항목 | 지금 (임시) | 반드시 바꿀 것 | 위치 | 코드 표시 |
|---|---|---|---|---|---|
| 2 | **캐시 판정** | `MODEL_SOURCE=none` → `NoCacheVerifier` (**항상 미적중**, 모든 메시지가 LLM으로 감. 유사도는 항상 `-`) | ML 팀원 모델 연결 (`MODEL_SOURCE=local` / `mlflow`, B3 단계) | `backend/app/verifier.py` | `# TODO(ML팀 연결)` |
| 3 | **모델 로딩 상태** | `/readyz`가 DB 연결만 확인 (DB가 꺼지면 503) | 모델 로딩 전에는 503 (쿠버네티스 startupProbe가 사용) | `backend/app/main.py` | `# TODO(ML팀 연결)` |
| 4 | **절감률·추정 절감액** | 계산하지 않음 (`/api/stats`의 `savings_rate`, `estimated_cost_without_cache_krw`, `estimated_savings_krw`가 `null`) | 기능 완성 후 계산식 확정 | `/api/stats` (`store.py`의 `stats()`) | |
| 6 | **docker-compose** | postgres만 (백엔드·프론트는 dev container에서 uvicorn·vite 직접 실행) | backend + postgres (+ mlflow) | 루트 `docker-compose.yml` | `# TODO(배포 단계)` |

- 이 표는 `CLAUDE.md`의 "임시 구현" 표와 같은 내용이다. **교체를 끝내면 두 곳 모두에서 해당 줄을 지운다.**
- 남은 임시 코드 찾기: `grep -rn "TODO(" backend/app frontend/src`

**교체 전까지 생기는 현상 (버그 아님)**
- 캐시 배지·답장 2개·유사도 화면은 실제로 볼 수 없다 (백엔드 테스트의 가짜 Verifier로만 검증됨).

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
| 로그 API | 처리 이력 로그 `GET /api/logs` (F5 로그 탭용) | ✅ |
| 고객 목록 API | `GET /api/conversations`(고객 목록), `GET /api/conversations/{id}`(대화 + 처리 안 한 추천), 고객 이름 자동 부여 | ✅ |
| F5-3 고객 목록 | 채팅 화면 왼쪽에 메신저식 고객 목록(최근 활동순, 답장 대기 표시, + 새 고객). 고객을 바꾸면 대화·처리 안 한 추천을 서버에서 불러옴. 좁은 화면은 위쪽 가로 줄 | ✅ |
| B1 DB | PostgreSQL 저장소 (`app` 스키마, 테이블 5개), 루트 docker-compose(postgres), `/readyz` DB 확인 | ✅ |
| F0 | Vite + React(JavaScript) 프로젝트, 버전 고정 | ✅ |
| F1 | 정적 채팅 화면 레이아웃 (좌: 대화, 우: 추천 카드, 상단: 업종) | ✅ |
| F2 | 입력·전송, 컴포넌트 3개 분리, 업종 상태 | ✅ |
| F3 | 백엔드 API 연결 (Vite 프록시), 로딩·에러 표시 | ✅ |
| F4 | 추천 카드 버튼 4개(사용·수정·다른 답장·거절), 빈칸 9종 색칠, 빈칸 남으면 전송 막기, 대조 예시 버튼 | ✅ |
| F5 | 탭 5개(채팅·대시보드·로그·시뮬레이션·설정), 대시보드(숫자 카드·최근 판정), 처리 이력 로그(필터·자동 새로고침) | ✅ (시뮬레이션·설정은 준비 중 안내) |
| B2 | 목업 캐시 | ML 팀원 담당 |

### 화면에서 지금 되는 것 / 안 되는 것
- ✅ 메시지 전송 → AI 답장 초안, 비용, 응답 시간 표시
- ✅ 업종 선택이 답장 말투에 반영됨 (메시지마다 업종을 함께 보냄)
- ✅ 추천 카드 버튼 4개, 빈칸 색칠·편집, 대시보드, 처리 이력 로그
- ✅ 왼쪽 고객 목록: 고객별 대화 전환, 새로고침해도 대화·처리 안 한 추천이 남음 (고객 메시지는 시연용으로 사장님 화면 입력창에 직접 입력)
- ✅ 좁은 화면(휴대폰)에서도 탭·표가 깨지지 않음 (탭 줄은 가로 스크롤)
- ❌ 시뮬레이션 그래프, 설정(기준값) → F6
- ❌ 캐시 적중 화면(답장 2개 고르기, 유사도·확률 값) → ML 연결(B3) 후 실제로 보임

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
│  │  ├─ verifier.py     캐시 판정 인터페이스      ⚠️ 임시: NoCacheVerifier
│  │  ├─ pipeline.py     문맥 필터 → 판정 → LLM → 기록
│  │  ├─ db.py           PostgreSQL 테이블 정의·연결
│  │  └─ store.py        저장/조회 (db.py 테이블 사용)
│  └─ tests/             pytest 54개 (실제 API 호출 없음, 기본 SQLite)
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
│  ├─ meeting/           회의 정리 (2026-10-06 스택·아키텍처)
│  └─ prompts/           단계별 작업 안내 (B1~B4, F0~F7)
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
| GET | `/api/logs?limit=100&type=` | 처리 이력 로그 (최신순). type: `conversation` `message` `decision` `llm_call` `regenerate` `feedback` `error` |
| GET | `/api/categories` | 업종 14개 (AI-Hub 데이터 기준) |
| GET | `/api/model` | 판정 방식, LLM 제공자·모델 (키가 인식됐는지 확인할 때 `llm_provider` 확인) |
| GET | `/healthz`, `/readyz` | 상태 확인 |

오류 코드: 404(없는 대화·판정), 422(입력 오류, 버튼과 판정 불일치), 409(피드백 중복), 502(LLM 호출 실패).
자세한 예시는 [`backend/README.md`](../backend/README.md).

---

## 5. 다음 할 일

F5까지 끝났다. 남은 일은 **ML 팀원 결과물이 있어야 하는 것**과 **없어도 되는 것**으로 나뉜다.

| 작업 | ML 필요 | 비고 |
|---|---|---|
| **B3 ML 연결** → 임시 구현 표 2·3번 교체 | ✅ 필요 | 판정 함수 + 모델 파일 3개. 아래 "아직 정해야 할 것" 합의 후 |
| **F6-b 시뮬레이션 그래프** (Recharts) | ✅ 필요 | 기준값별 적중률·정확도·100건당 맞는/틀린 캐시·LLM 호출 수 데이터 |
| F6-a 설정 화면 (기준값 전역 상태, Context) | 불필요 | 지금은 캐시 판정이 없어 값을 바꿔도 결과는 같음 |
| ~~DB 연결 (PostgreSQL)~~ | 불필요 | ✅ 2026-10-07 완료 (백엔드 담당이 진행) |
| 절감률 계산식 → 임시 구현 표 4번 | 불필요 | 캐시 적중이 생겨야 0이 아닌 값이 나옴 |
| F7 빌드·nginx, B4 쿠버네티스 | 거의 불필요 | ML 연결 후 모델 파일 볼륨·startupProbe만 추가 |

**ML 팀원에게 미리 요청할 것**: 판정 함수(`recommend(text, category, threshold)`처럼 import 가능한 형태), 모델 파일 3개 위치·이름, scikit-learn·LightGBM 정확한 버전, 시뮬레이션 데이터(기준값 0.76을 고를 때 쓴 val 결과), 검증용 샘플 10건과 기대 결과.

### 회의(2026-10-06)로 정해진 것
- **A안**: 이 저장소의 React + FastAPI가 서비스 본체, ML 팀원의 판정 로직은 `Verifier`로 연결 (`MODEL_SOURCE=local`)
- **판정 2단계**: 유사도 ≥ 0.8(`SIMILARITY_THRESHOLD`) → LightGBM 확률 ≥ 0.76(`DEFAULT_THRESHOLD`) ✅ 설정 반영
- **업종 14개** (가구인테리어 … 패션) ✅ 백엔드·프론트 반영 · **빈칸 = 개체명 9종** ✅ 백엔드 반영 (`SLOT_NAMES`)
- **모델 파일 3개**: 캐시·답장 틀 `.parquet`, 캐시 벡터 `.npy`, `verifier_lgbm.pkl`(joblib) · 로딩 약 25초
- **임베딩**: sentence-transformers 6.1 + BAAI/bge-m3 (PyTorch 2.14), GPU 없으면 CPU
- **"금일/금요일"** 같은 차이는 LightGBM 단어군·숫자 특징이 구분

### ML 팀원과 아직 정해야 할 것 (B3 전)
- 판정 함수 전달 방식: `server.py`의 판정 로직을 import 가능한 함수(`semcache_core.recommend()`)로 분리할지
- 파일 3개의 정확한 경로·이름, `model_version` 표기
- **Python 3.13**에서 `verifier_lgbm.pkl` 로딩: 학습 환경(3.10)과 scikit-learn 1.7·LightGBM 4.7 **같은 버전**, torch 2.14·sentence-transformers 6.1의 3.13 설치 확인
- `HF_HOME`(bge-m3 캐시 위치)
- MLflow를 쓸지 (회의 문서에는 없음), 쓴다면 등록 모델 이름
- 검증용 `tests/fixtures/sample_10.csv`와 비교할 결과 파일, 허용 오차
- `/admin/reload` 호출 방식·인증, 문맥 필터 담당(백엔드 / ML), 모델 실패 시 처리

⚠️ **각자 PC의 `.env` 확인**: `.env.example`은 `DEFAULT_THRESHOLD=0.76`, `SIMILARITY_THRESHOLD=0.8`로 바뀌었다. 예전에 만든 `.env`에 `0.62`가 남아 있으면 그 값이 우선하므로 직접 고친다.

---

## 6. 알아둘 점

- **OpenAI 요금**: `.env`에 키가 있으면 메시지·다시 생성마다 실제 호출(1건 약 1~2원). 확인용으로는 `OPENAI_API_KEY=`를 앞에 붙여 목업으로 띄운다.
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
- [ ] **웹 공유**: A(터널) / B(배포), 요금 처리(목업 / 실제 키 + 사용 한도)
- [ ] **ML 팀원 요청 사항** 전달 (5장)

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

참고: 중간에 다른 프로젝트의 HAPT 데이터(80MB)가 실수로 커밋·푸시되어, 로컬 reset + 강제 푸시로 원격 기록에서 제거했다. 터미널 푸시가 "Repository not found"로 실패하면 Windows 자격 증명 관리자의 `git:https://github.com` 항목을 지우고 다시 로그인한다.
