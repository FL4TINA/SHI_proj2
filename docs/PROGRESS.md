# 진행 현황 · 인수인계 문서

> 마지막 갱신: 2026-10-06 · 작업 브랜치: **`BackEnd`** (백엔드·프론트엔드 모두 이 브랜치에서 작업)
>
> 다른 PC에서 이어서 작업할 때 이 문서부터 읽는다. 프로젝트 규칙은 루트 [`CLAUDE.md`](../CLAUDE.md), 단계별 작업 안내는 [`docs/prompts/`](prompts/README.md),
> ML 팀원 시스템과 회의 결정 사항은 [`docs/meeting/2026-10-06_스택_아키텍처.md`](meeting/2026-10-06_스택_아키텍처.md).

---

## ⚠️ 먼저 알아야 할 것: 임시 구현 (반드시 나중에 교체)

**DB와 ML 모델이 아직 완성되지 않아서, 아래 부분은 "자리만 맞춘 임시 구현"이다.**
API 주소와 응답 형식은 확정본이므로 프론트엔드는 그대로 두고, **백엔드 안쪽만 교체**하면 된다.
교체할 때 함수 이름·인자·반환 형식은 유지한다.

| # | 항목 | 지금 (임시) | 반드시 바꿀 것 | 위치 | 코드 표시 |
|---|---|---|---|---|---|
| 1 | **저장소** | 서버 **메모리**에 저장. **서버를 다시 켜면 대화·판정·피드백·통계가 전부 사라짐** | PostgreSQL + SQLAlchemy (`app` 스키마, 테이블: conversations / messages / decisions / feedback) | `backend/app/store.py`, `main.py`의 `ConversationStore()` | `# TODO(DB 단계)` |
| 2 | **캐시 판정** | `MODEL_SOURCE=none` → `NoCacheVerifier` (**항상 미적중**, 모든 메시지가 LLM으로 감. 유사도는 항상 `-`) | ML 팀원 모델 연결 (`MODEL_SOURCE=local` / `mlflow`, B3 단계) | `backend/app/verifier.py` | `# TODO(ML팀 연결)` |
| 3 | **모델 로딩 상태** | `/readyz`가 항상 200 | 모델 로딩 전에는 503 (쿠버네티스 startupProbe가 사용) | `backend/app/main.py` | `# TODO(ML팀 연결)` |
| 4 | **절감률·추정 절감액** | 계산하지 않음 (`/api/stats`의 `savings_rate`, `estimated_cost_without_cache_krw`, `estimated_savings_krw`가 `null`) | 기능 완성 후 계산식 확정 | `/api/stats` (`store.py`의 `stats()`) | |
| 5 | **처리 이력 로그** | 서버 메모리, 최근 5000개까지 (**재시작하면 사라짐**) | PostgreSQL `events` 테이블 | `backend/app/store.py`의 `add_event` / `list_events` | `# TODO(DB 단계)` |
| 6 | **docker-compose** | 없음 (컨테이너 안에서 uvicorn·vite 직접 실행) | backend + postgres (+ mlflow) | 루트 | |

- 이 표는 `CLAUDE.md`의 "임시 구현" 표와 같은 내용이다. **교체를 끝내면 두 곳 모두에서 해당 줄을 지운다.**
- 남은 임시 코드 찾기: `grep -rn "TODO(" backend/app frontend/src`

**교체 전까지 생기는 현상 (버그 아님)**
- 백엔드를 재시작하면 화면에 보이던 대화가 백엔드에는 없어서, 다음 메시지가 "대화를 찾을 수 없습니다"(404)가 될 수 있다 → 브라우저를 새로고침하면 새 대화가 만들어진다.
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
3. 컨테이너 터미널 **2개**를 열어 각각 실행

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
4. 테스트
   ```bash
   cd /workspace/backend && pytest          # 백엔드 (실제 API 호출 없음)
   cd /workspace/frontend && npm run lint   # 프론트 코드 검사 (oxlint)
   ```

---

## 2. 지금까지 한 것

| 단계 | 내용 | 상태 |
|---|---|---|
| 개발 환경 | dev container (Python 3.13 + Node.js 22), 포트 8000·5173 전달 | ✅ |
| B1 | 캐시 없는 챗봇: OpenAI 답장 + 목업, 토큰·비용(원) 계산, 문맥 필터, Verifier 자리 | ✅ (저장은 메모리 임시) |
| B1 나머지 | 피드백·다시 생성·판정 목록·통계 API | ✅ (메모리 임시) |
| 로그 API | 처리 이력 로그 `GET /api/logs` (F5 로그 탭용) | ✅ (메모리 임시) |
| F0 | Vite + React(JavaScript) 프로젝트, 버전 고정 | ✅ |
| F1 | 정적 채팅 화면 레이아웃 (좌: 대화, 우: 추천 카드, 상단: 업종) | ✅ |
| F2 | 입력·전송, 컴포넌트 3개 분리, 업종 상태 | ✅ |
| F3 | 백엔드 API 연결 (Vite 프록시), 로딩·에러 표시 | ✅ |
| B2 | 목업 캐시 | ML 팀원 담당 |

### 화면에서 지금 되는 것 / 안 되는 것
- ✅ 메시지 전송 → AI 답장 초안, 비용, 응답 시간 표시
- ✅ 업종 선택이 답장 말투에 반영됨 (메시지마다 업종을 함께 보냄)
- ❌ 추천 카드 버튼 4개(이 답장 사용 / 수정 후 사용 / 다른 답장(AI) / 거절) → **F4에서 구현** (백엔드 API는 준비됨)
- ❌ 대시보드·시뮬레이션·설정 탭 → F5, F6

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
│  │  └─ store.py        저장소                    ⚠️ 임시: 메모리
│  └─ tests/             pytest 45개 (실제 API 호출 없음)
├─ frontend/             React + Vite
│  ├─ vite.config.js     /api → localhost:8000 프록시, 파일 감시 polling
│  └─ src/
│     ├─ App.jsx         상태(업종·대화·응답·로딩·에러)를 가진 부모
│     ├─ api.js          백엔드 호출 모음 (fetch)
│     └─ components/     CategorySelect, ChatPanel, SuggestionCard
├─ docs/
│  ├─ PROGRESS.md        이 문서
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
                                          └─ 판정 기록 (⚠️ 지금은 메모리)
```

---

## 4. 백엔드 API (확정 형식)

| 메서드 | 경로 | 설명 |
|---|---|---|
| POST | `/api/conversations` | `{category?}` → `{conversation_id}` |
| POST | `/api/conversations/{id}/messages` | `{text, category, threshold?}` → 답장 초안 (`decision_id`, `source`, `suggestions`, `cost_krw` …) |
| POST | `/api/decisions/{id}/feedback` | `{action, final_text?}` · action: `template_1`/`template_2`(캐시 답장), `llm`, `edited`, `reject`. reject가 아니면 `final_text`가 사장님 답장으로 대화 기록에 들어감 |
| POST | `/api/decisions/{id}/regenerate` | 다른 답장(AI). 메시지 API와 같은 형식, 새 `decision_id` |
| GET | `/api/decisions?limit=20` | 최근 판정 목록 (피드백 포함) |
| GET | `/api/stats` | 메시지·캐시 적중·LLM 호출·다시 생성·피드백 수, 실제 비용 (절감률은 ⚠️ null) |
| GET | `/api/logs?limit=100&type=` | 처리 이력 로그 (최신순). type: `conversation` `message` `decision` `llm_call` `regenerate` `feedback` `error` (⚠️ 메모리) |
| GET | `/api/categories` | 업종 14개 (AI-Hub 데이터 기준) |
| GET | `/api/model` | 판정 방식, LLM 제공자·모델 (키가 인식됐는지 확인할 때 `llm_provider` 확인) |
| GET | `/healthz`, `/readyz` | 상태 확인 |

오류 코드: 404(없는 대화·판정), 422(입력 오류, 버튼과 판정 불일치), 409(피드백 중복), 502(LLM 호출 실패).
자세한 예시는 [`backend/README.md`](../backend/README.md).

---

## 5. 다음 할 일

| 순서 | 작업 | 비고 |
|---|---|---|
| 1 | **F4** 추천 카드 완성: 버튼 4개 → feedback/regenerate API, `{날짜}` 빈칸 색칠, 배지 "캐시 · 비용 0원" / "AI 생성 · 비용 n원", 대조 예시 버튼 | 백엔드 준비됨 |
| 2 | **F5** 탭 4개(채팅·대시보드·시뮬레이션·설정), 대시보드 = `/api/stats` + `/api/decisions` | |
| 3 | **F6** 설정의 기준값(threshold) 전역 상태(Context) / 시뮬레이션 그래프(Recharts) | 시뮬레이션 데이터는 ML 팀원 B2 필요 |
| 나중 | **DB 연결** → 임시 구현 표 1·5·6번 교체 | |
| 나중 | **B3 ML 연결** → 임시 구현 표 2·3번 교체 | ML 팀원과 아래 항목 합의 후 |
| 나중 | 절감률 계산식 확정 → 임시 구현 표 4번 | |
| 마지막 | **B4** 쿠버네티스, **F7** 빌드·nginx 배포 | |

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
- **개발 모드에서 대화가 2개 생성됨**: React StrictMode가 `useEffect`를 두 번 실행하기 때문. 앞쪽 결과는 버리므로 동작에는 문제 없고, 빌드 결과에서는 한 번만 실행된다.
- **파일 저장 후 화면 자동 반영**: Windows 폴더를 컨테이너에 연결해서 `vite.config.js`에 `usePolling`을 켜 둠. 저장소를 WSL 안으로 옮기면 더 빠르다.
- **코드 검사 도구**: Vite 템플릿이 **oxlint**를 쓴다. devcontainer에 설치되는 ESLint 확장은 이 프로젝트에서 동작하지 않는다 (기능상 문제 없음).
- **버전 고정**: `requirements.txt`, `package.json` 모두 정확한 버전(`==`, `^` 없음). 패키지를 추가할 때도 고정한다.
- **openai SDK 3.x**: `chat.completions` + `response_format={"type": "json_object"}` 방식 사용 (설치 후 확인함).
- **`.env`는 절대 커밋하지 않는다** (`.gitignore`에 포함됨).
