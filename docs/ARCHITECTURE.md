# 프로그램 구조와 흐름

> 기준: 2026-10-08 (B2 가짜 판정기까지), 고객 화면·자동 답장·실시간은 2026-10-13 (1장 머리말, 3장, 4-4) · 진행 현황·할 일은 [`PROGRESS.md`](PROGRESS.md), 규칙은 [`../CLAUDE.md`](../CLAUDE.md)

소상공인 고객 문의 자동 답장 챗봇이다. 고객 메시지가 오면 **캐시(저장된 답장 틀)**로 답할 수 있는지 먼저 판정하고, 안 되면 **LLM(OpenAI)**으로 답장을 만든다. 목적은 LLM 비용 절감이다.
2026-10-13부터 고객은 **고객 화면(`/chat`)**에서 문의하고 **AI가 바로 답한다**(자동 답장). 사장님은 관리 화면(`/`)에서 모든 대화를 실시간으로 보고, 고객별로 자동 답장을 끄고 직접 답하거나 초안을 골라 보낸다 (아래 4-4). 그 전의 "사장님이 초안을 골라 보내는" 방식은 "자동 답장 꺼짐"으로 남아 있다.

---

## 1. 한눈에 보기

```
┌──────────────── 브라우저 (http://localhost:5173) ────────────────┐
│  React 화면: 탭 5개 (채팅 응대 · 대시보드 · 로그 · 시뮬레이션 · 설정)   │
│  채팅 응대 = [고객 목록] [대화 내역 + 입력창] [답장 추천 카드]          │
└───────────────────────────┬──────────────────────────────────────┘
                            │ fetch('/api/...')
                 ┌──────────▼──────────┐
                 │ Vite 개발 서버 (5173) │  /api 요청을 8000으로 넘김 (프록시)
                 └──────────┬──────────┘
                            │
┌───────────────────────────▼──────────────────────────────────────┐
│ FastAPI 백엔드 (http://localhost:8000)                             │
│   main.py (API) → pipeline.py (처리 흐름)                           │
│       ├─ 문맥 필터                                                  │
│       ├─ Verifier (캐시 판정)  none | mock | local(실제 모델)       │
│       ├─ LLMClient            OpenAI | MockLLM(키 없을 때)          │
│       └─ store.py (저장)                                            │
└───────────────┬───────────────────────────────┬───────────────────┘
                │ SQLAlchemy                    │ HTTPS (키가 있을 때만)
     ┌──────────▼──────────┐           ┌────────▼────────┐
     │ PostgreSQL 18.6     │           │  OpenAI API      │
     │ (Docker, 5432)      │           │  (LLM_MODEL)     │
     └─────────────────────┘           └─────────────────┘
```

**실행 위치**
| 무엇 | 어디서 | 켜는 법 |
|---|---|---|
| 백엔드(8000)·프론트엔드(5173) | VS Code **dev container** 안 (Python 3.13 + Node.js 22) | 컨테이너 터미널에서 `uvicorn` / `npm run dev` |
| PostgreSQL(5432) | Windows의 Docker (루트 `docker-compose.yml`) | Windows 터미널에서 `docker compose up -d postgres` |
| 배포 형태 (F7) | Docker: postgres + backend(이미지 `backend/Dockerfile`, 127.0.0.1:8001) + frontend(nginx, 80) | `docker compose up -d --build` → http://localhost |
| 쿠버네티스 (B4) | Docker Desktop 쿠버네티스, 네임스페이스 `semcache`: postgres(StatefulSet) + backend(관리용 NodePort 30801) + frontend(LoadBalancer 80). 이미지는 F7과 같음 | `k8s/README.md` → http://localhost |

백엔드는 컨테이너 안에 있어서 DB를 `host.docker.internal:5432`로 찾아간다. API 키는 백엔드 `.env`에만 있고, 브라우저는 OpenAI를 직접 부르지 않는다.

---

## 2. 폴더 구조

```
SHI_proj2/
├─ backend/
│  ├─ app/
│  │  ├─ main.py       API 주소 정의 (요청·응답 형식 검사)
│  │  ├─ pipeline.py   메시지 처리 흐름: 문맥 필터 → 판정 → 같은 답장 합치기·요일 불일치 빼기 → (LLM) → 기록
│  │  ├─ time_guard.py 요일 불일치 막기 (임시 규칙)
│  │  ├─ profiles.py   업종별 답장 가이드·가게 정보, 캐시 답장 {조직}(택배사) 채우기
│  │  ├─ inquiry.py    문의 구분 (배송/환불/구매/문의, 고객 목록용)
│  │  ├─ verifier.py   캐시 판정기: NoCacheVerifier(항상 미적중), MockVerifier(가짜), LocalVerifier(실제 모델)
│  │  ├─ model_manager.py 모델 로딩 상태·무중단 교체
│  │  ├─ llm.py        LLM: OpenAILLM, MockLLM, 비용(원) 계산
│  │  ├─ prompts.py    답장 프롬프트, 빈칸 10종(SLOT_NAMES)·빈칸 찾기
│  │  ├─ store.py      저장·조회 (대화·메시지·판정·피드백·로그·통계)
│  │  ├─ db.py         PostgreSQL 테이블 정의, 연결, 테이블 만들기
│  │  └─ settings.py   루트 .env 읽기
│  ├─ data/            가짜 판정기 캐시 20개, 임시 시뮬레이션 곡선, 예시 문의 (CSV, mock/none일 때)
│  └─ tests/           pytest 96개 (기본 SQLite, 실제 API·실제 모델 호출 없음)
├─ frontend/src/
│  ├─ App.jsx          상태를 가진 부모: 탭, 업종, 고객 목록, 선택 고객, 대화, 추천, 기다림
│  ├─ api.js           백엔드 호출 함수 모음
│  ├─ slots.js         빈칸 10종 정규식 (백엔드 SLOT_NAMES와 같은 목록)
│  ├─ format.js        시각·점수·원화·적중 확률 % 표시
│  ├─ components/      TabBar, CategorySelect, CustomerList, ChatPanel, SuggestionCard, SlotText
│  └─ pages/           DashboardPage, LogPage, PlaceholderPage(시뮬레이션·설정 자리)
├─ docker-compose.yml  개발용 PostgreSQL
└─ docs/               PROGRESS(진행), ARCHITECTURE(이 문서), meeting(ML 합의), prompts(단계 안내)
```

---

## 3. 화면

| 탭 | 내용 | 쓰는 API |
|---|---|---|
| **채팅 응대** | 왼쪽 고객 목록(최근 활동순, "답장 대기" 표시, + 새 고객) / 가운데 대화 내역·입력창·예시 버튼 / 오른쪽 답장 추천 카드 | conversations, messages, feedback, regenerate |
| 대시보드 | 숫자 카드(메시지·캐시 적중·LLM 호출·비용 등), 최근 판정 목록 | stats, decisions |
| 로그 | 처리 이력 (종류별 필터, 자동 새로고침) | logs |
| 시뮬레이션·설정 | 준비 중 안내 (F6에서 만듦) | (simulation) |

**답장 추천 카드**
- 배지: 캐시면 "캐시 · 비용 0원", LLM이면 "AI 생성 · 비용 n원"
- 유사도, 적중 확률, 응답 시간
- 답장 1~2개. 캐시 답장 위에는 "적중 확률 n%" 박스 (10% 단위로 붉은색 → 초록색)
- 빈칸 `{날짜}` 등은 노란색. 빈칸이 남아 있으면 바로 보내지 않고 편집창을 연다
- 버튼 4개: **이 답장 사용 / 수정 후 사용 / 다른 답장(AI) / 거절**

고객 메시지는 **고객 화면 `/chat`**에서 온다 (2026-10-13). 사장님 화면 입력창은 기본이 사장님 직접 메시지이고, "고객으로 입력(시연)"으로 바꾸면 예전처럼 고객 메시지를 직접 넣을 수 있다.

---

## 4. 주요 흐름

### 4-1. 화면을 열 때
```
App 시작
 → GET /api/conversations        고객 목록 (비어 있으면 POST /api/conversations로 1명 만듦)
 → 가장 최근 고객 선택
 → GET /api/conversations/{id}   그 고객의 메시지 전체 + 처리 안 한 추천(pending)
 → 대화 내역과 추천 카드 표시
```
고객을 바꿀 때도 마지막 단계(대화 하나 불러오기)를 다시 한다. 그래서 새로고침해도 대화와 처리 안 한 추천이 남는다.

### 4-2. 고객 메시지를 보낼 때 (핵심)
```
POST /api/conversations/{id}/messages  {text, category, threshold?}
 │
 ├─ 1) 고객 메시지 저장 (messages), 로그 "message"
 ├─ 2) 문맥 필터: "네", "그거요"처럼 짧거나 앞 대화에 기대는 말이면 캐시 판정을 건너뜀
 ├─ 3) Verifier.recommend(text, category, threshold)
 │      → {hit, similarity, hit_prob, cluster, templates[], policy}
 ├─ 4) 같은 답장 틀 합치기, 빈 답장 빼기, 요일 불일치 답장 빼기 (문의에 요일이 있는데 답장의 금일·오늘 등과 어긋나면, time_guard.py)
 ├─ 5-a) 적중 + 답장 틀 있음 → 캐시 답장 최대 2개, 비용 0원, LLM 안 부름
 └─ 5-b) 그 밖 → LLM 호출 (가까운 캐시의 답장 틀을 "참고 답장"으로 넣음)
          → 답장 1개, 토큰 수·비용(원)·시간 기록
 ├─ 6) 판정 저장 (decisions), 로그 "decision" (+ LLM이면 "llm_call")
 └─ 응답: decision_id, source(cache|llm), reason(판정 이유), suggestions[], similarity, hit_prob, cost_krw …
    reason: accepted below_threshold ambiguous_intent too_short no_template context_filter weekday_conflict unknown_category no_cache regenerated
    (서비스 규칙이 모델 판정보다 우선: 모델이 적중이어도 요일이 어긋나면 weekday_conflict)
```
`threshold`를 안 보내면 기본값: 실제 모델이면 그 모델의 `thresholds.json` 값(**0.7147955…**, 2026-10-14 모델), 모델이 없으면(none/mock) `.env`의 `DEFAULT_THRESHOLD`(0.8175606002894978).

### 4-3. 추천 카드 버튼
| 버튼 | API | 기록되는 것 | 대화에 |
|---|---|---|---|
| 이 답장 사용 | `POST /api/decisions/{id}/feedback` | `template_1`·`template_2`(캐시) 또는 `llm` | 사장님 말풍선 추가 |
| 수정 후 사용 | 같음 | `edited` + 실제 보낸 문장 | 사장님 말풍선 추가 |
| 거절 | 같음 | `reject` | 추가 안 함 (고객은 계속 "답장 대기") |
| 다른 답장(AI) | `POST /api/decisions/{id}/regenerate` | 같은 메시지로 새 판정(LLM) | — |

빈칸만 채운 경우는 "그 답장 사용"으로, 다른 글자까지 고치면 `edited`로 기록한다. 한 판정에는 피드백을 한 번만 받는다 (중복이면 409).

### 4-4. 고객 화면 · 자동 답장 · 실시간 (2026-10-13)
```
고객 화면 /chat                       백엔드                                  사장님 화면 /
 가게 선택 → POST /api/public/conversations → 대화 + 토큰(HMAC)        ──[conversation]──▶ 목록에 새 고객
 문의 → POST /api/public/conversations/{id}/messages
                                      ├ [typing on] ─────────────────────▶ "작성 중…"
        ◀──[message customer]─────────┤ 고객 메시지 저장 ────────────────▶ 말풍선
                                      ├ 판정 (4-2와 같음) ──[decision]──▶ (자동 답장 꺼짐이면 추천 카드)
                                      ├ 자동 답장 켜짐: 빈칸을 모두 채워 저장 (role bot, 처리 기록 auto)
        ◀──[message bot]──────────────┤ ─────────────────────────────────▶ "AI 자동 답장" 말풍선
                                      └ [typing off]
        ◀──[message owner]──── POST /api/conversations/{id}/owner-messages ◀── 사장님 직접 답장 (언제든)
```
- 실시간은 **SSE**: 고객 `GET /api/public/conversations/{id}/stream?token=`(그 대화의 message·typing만), 사장님 `GET /api/events`(전부 + decision·conversation). 이벤트는 저장소(`store.py`)가 DB 커밋 뒤에 `events.EventHub`로 발행한다. 서버 메모리 안 전달이라 backend 1개일 때만 정확하다 (CLAUDE.md 임시 구현 표).
- 끊기면 브라우저 `EventSource`가 다시 연결하고, 화면은 놓친 메시지를 다시 받는다 (고객 `?after=`, 사장님은 목록·대화 다시 불러오기). 같은 메시지가 실시간·API 응답 양쪽으로 와도 id로 합친다.
- 자동 답장 빈칸 값: 가게 정보(택배사) → 업종 `auto_fill`({시간}) → 공통 `_auto_fill`(상품명 "주문하신 상품", 날짜 "내일" …). `backend/data/category_profiles.json`.
- 사장님 화면 "자동 답장" 스위치 = `PATCH /api/conversations/{id}` {auto_reply}. 끄면 4-2·4-3의 추천 카드 방식.
- 배포(nginx): `/chat`·`/api/public/`·`/assets/`는 비밀번호 없음, `/`·`/api/`(사장님)는 `SITE_USER`·`SITE_PASSWORD`. 실시간 주소는 버퍼링 끔.

### 4-5. 고객 로그인 · 내 문의 기록 · 게스트 (2026-10-14)
```
고객 화면 /chat                                   백엔드 (accounts.py, public.py)
 로그인 화면 ── POST /api/public/login {email, password} ──▶ scrypt 해시 확인 → 로그인 토큰 "{고객 번호}.HMAC"
   │                                                      (틀린 이메일·비밀번호는 같은 401)
   ├ 시작 화면 + 내 문의 기록 ── GET /api/public/me/conversations (X-Customer-Token) ──▶ 내 대화 + 대화 토큰
   │    └ 기록을 누르면 받은 대화 토큰으로 지난 대화를 그대로 연다 (4-4와 같은 API)
   ├ 새 문의 ── POST /api/public/conversations + X-Customer-Token ──▶ conversations.customer_id = 고객
   └ [게스트로 시작] · /chat?guest ── 로그인 토큰 없이 ──▶ customer_id 비움, 이름 "게스트 N"(순번)
```
- 게스트 대화도 DB에 남는다 (사장님 실시간 보기·LLM 비용 기록). 고객 쪽 기록 목록에만 안 나온다. 자동 삭제 없음.
- 사장님 화면 고객 목록(`GET /api/conversations`)의 `customer_email`: 회원이면 이메일([회원]), 비면 [게스트]. 사장님 화면에서 만든 시연 대화도 [게스트].
- 로그인 상태는 브라우저 `localStorage`의 `tocr-session`. 로그인·로그아웃하면 열린 대화(`tocr-chat`)를 닫는다. 저장된 토큰이 틀리면(`GET /me` 401) 로그인 화면으로.
- 회원가입은 없다. 시연 계정은 `backend/data/demo_accounts.json`을 서버가 켜질 때 넣는다 (없는 이메일만).
- [관리자 모드]는 `/`로 보내기만 한다. 배포본은 nginx 비밀번호 창이 뜬다.

---

## 5. 캐시 판정 (Verifier)

`MODEL_SOURCE` 설정으로 판정기를 고른다. 모두 같은 `recommend()` 형식을 지켜서 바꿔 끼울 수 있다.

| 값 | 판정기 | 상태 |
|---|---|---|
| `none` (코드 기본값) | 항상 미적중 → 모든 메시지가 LLM | ✅ |
| `mock` | **가짜 판정기**: 가장 가까운 캐시(글자 비교) → 확률(시점 단어·숫자가 다르면 ×0.6) → 확률 ≥ 기준값이면 적중 | ✅ 개발·시연용 |
| `local` | ML 판정 패키지 `semcache_core` 1.1.0+full20261014 + 전달 폴더 `MODEL_DIR/<MODEL_VERSION>` | ✅ 10-14 (ML 전체 데이터 모델 `full-source-split-20261014-precision95-maxcoverage-v1`, 정식 운영 승인 전. 10-12 앙상블에서 교체) |
| `mlflow` | 위와 같고, 모델을 MLflow에서 내려받음 | ⏳ MLflow 주소·인증 결정 후 |

**실제 모델의 판정 (ML 전체 데이터 모델 10-14 기준)**: BGE·E5 임베딩 2개(CPU)로 캐시 647개 중 가까운 캐시를 찾고 → 앙상블(LightGBM 17.5% + 문자 TF-IDF/SGD 82.5%) 점수 ≥ 0.7148 이면 적중. 유사도 필터는 없다. test 정밀도 95.05%·추천율 28.90% (의도 일치 기준, 분류기 학습 1,913,120건). 10-12 앙상블은 0.723·정밀도 95.02%·처리 비율 33.23%였다. 판정 약 0.1~0.4초, 서버 시작 때 로딩·샘플 10건 검증 약 40초 (그동안 `/readyz` 503).

**모델 교체**: 파이프라인 담당이 새 전달 폴더를 `MODEL_DIR`에 넣고 스크립트·curl로 `POST /admin/reload {"version": "<폴더 이름>"}`를 부른다 (관리자 토큰 필요). 백엔드는 새 모델을 따로 읽고 샘플 10건으로 검증한 뒤에만 바꾸고, 실패하면 기존 모델을 유지한다(422). 같은 임베딩 조건이면 BGE를 다시 읽지 않는다. 시뮬레이션 곡선·예시 문의도 같은 전달 폴더에서 읽어 함께 바뀐다 (Airflow는 쓰지 않는다).

---

## 6. LLM

| 항목 | 내용 |
|---|---|
| 구현 | `OpenAILLM`(공식 SDK, `LLM_MODEL` 기본 gpt-4o, JSON 응답) / `MockLLM`(키가 없으면 자동, 고정 답장 + 가짜 토큰 수) |
| 넣는 것 | 업종, **업종 답장 가이드·가게 정보**(`data/category_profiles.json`, 해당 업종만), 최근 대화 3턴, 고객 메시지, 참고 답장 |
| 규칙 | 존댓말 1~2문장, 날짜·가격 등은 지어내지 말고 빈칸 10종으로 남김 |
| 실패 | 15초 타임아웃, 1번 재시도, 그래도 실패하면 502 |
| 비용 | `(입력 토큰 × 입력 단가 + 출력 토큰 × 출력 단가) / 1,000,000 × 환율` (단가·환율은 `.env`) |

지금 쓰는 LLM은 `GET /api/model`의 `llm_provider`(`openai` / `mock`)로 확인한다. `mock`이면 화면의 비용도 가짜 값이다.

---

## 7. 데이터 (PostgreSQL `app` 스키마)

```
conversations ─1:N─ messages
      │                │
      └──1:N── decisions ─(message_id)─┘
                   │  └─ regenerated_from → decisions (다른 답장이면 원래 판정)
                   └─1:1─ feedback
events (처리 이력 로그, 대화·판정 id를 참고로만 가짐)
```

| 테이블 | 주요 칸 |
|---|---|
| conversations | id, customer_name("고객 {id}"), category, created_at |
| messages | id, conversation_id, role(customer/owner), text, created_at |
| decisions | message_id, category, history(당시 대화), verifier, model_version, threshold, skipped_by_filter, hit, similarity, hit_prob, reason(판정 이유), cluster(JSON), reference_templates, source, suggestions(JSON), llm_model, input/output_tokens, cost_krw, latency_ms, regenerated_from |
| feedback | decision_id(하나만), action, final_text |
| events | type(conversation·message·decision·llm_call·regenerate·feedback·error), message, data(JSON) |

서버가 시작할 때 없는 테이블만 만든다. 이미 있는 테이블의 구조는 고치지 않으므로 칸을 바꾸면 `backend/README.md`의 "DB 변경 기록" SQL을 실행한다.

---

## 8. API 목록

| 메서드 | 주소 | 하는 일 |
|---|---|---|
| POST | `/api/conversations` | 고객(대화) 만들기 |
| GET | `/api/conversations` | 고객 목록 (업종, 문의 구분: 배송/환불/구매/문의) |
| GET | `/api/conversations/{id}` | 대화 하나 + 처리 안 한 추천 |
| POST | `/api/conversations/{id}/messages` | 고객 메시지 → 답장 초안 |
| POST | `/api/decisions/{id}/feedback` | 사장님 선택 기록 |
| POST | `/api/decisions/{id}/regenerate` | 다른 답장(AI) |
| GET | `/api/decisions` | 최근 판정 |
| GET | `/api/stats` | 통계 (절감률·추정 절감액 포함) |
| GET | `/api/logs` | 처리 이력 |
| GET | `/api/simulation` | 기준값별 곡선 (실제 모델이면 그 모델의 곡선, 아니면 임시) |
| GET | `/api/examples` | 예시 문의 (실제 모델이면 그 모델의 예시, 아니면 임시) |
| GET | `/api/categories` | 업종 14개 |
| GET | `/api/model` | 판정기·모델 버전·기본 기준값·LLM 종류 |
| GET | `/healthz`, `/readyz` | 살아 있음 / 준비됨 (DB가 꺼졌거나 처음 모델 로딩 전·실패면 503) |
| POST | `/admin/reload` | 모델 교체 (관리자 토큰, 화면에서는 못 부름) |

요청·응답 예시는 [`../backend/README.md`](../backend/README.md).

---

## 9. 설정 (`.env`, 루트)

| 이름 | 뜻 | 예시 |
|---|---|---|
| `OPENAI_API_KEY` | 비우면 MockLLM | — |
| `LLM_MODEL`, `LLM_PRICE_*`, `USD_KRW` | LLM 모델·단가·환율 | gpt-4o, 2.50, 10.00, 1400 |
| `MODEL_SOURCE` | 판정기 (`none`·`mock`·`local`·`mlflow`) | local |
| `DEFAULT_THRESHOLD` | 모델이 없을 때(none/mock)의 기준값. 실제 모델은 `thresholds.json` | 0.8175606002894978 |
| `MODEL_DIR`, `MODEL_VERSION` | 실제 모델 전달 폴더 위치와 이름 | /workspace/ml-pipeline/data/10_delivery, full-source-split-20261014-precision95-maxcoverage-v1 |
| `MODEL_REQUIRE_READY` | 로딩·교체 때 샘플 10건 검증 | true |
| `MODEL_ADMIN_TOKEN` | `/admin/reload` 관리자 토큰 (비우면 교체 불가) | — |
| `POSTGRES_*` | DB 접속 (docker-compose와 같은 값) | semcache / change-me / semcache, host.docker.internal:5432 |

`.env`는 git에 올리지 않는다. 바꾼 뒤에는 백엔드를 다시 켠다.

---

## 10. 아직 임시인 것

| 항목 | 지금 | 나중에 |
|---|---|---|
| 캐시 판정 | `local` = ML 전달본 (운영 승인 전), `mlflow` 없음 | 운영 승인된 모델, `mlflow` 방식 |
| 배포 | dev container에서 직접 실행, DB만 Docker | backend·frontend 컨테이너, 쿠버네티스 (F7·B4) |
| 고객 메시지 | 사장님 화면에서 직접 입력 (시연용) | 실제 메신저 연동은 범위 밖 |
