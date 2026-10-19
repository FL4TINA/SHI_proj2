# 진행 현황 · 인수인계 문서

> **마지막 갱신: 2026-10-15 — 개발 완료, 발표·질문만 남음.** 최신 브랜치 **`New_Model`** (GitHub에 올라가 있음, `EX`보다 앞섬).
> 발표 준비(핵심 숫자, 슬라이드 수정 사항, 예상 질문과 답, 시연 순서)는 **[`발표_준비.md`](발표_준비.md)**. 공부용 코드 해설 PDF는 `docs/백엔드_코드_해설.pdf`·`docs/프론트엔드_코드_해설.pdf` (Git에 안 올림, 필요하면 다시 만들어 달라고 한다).
>
> **지금 상태 한눈에**
> - 서비스: 고객 화면 `/chat`(로그인·게스트, AI 자동 답장) + 사장님 화면 `/`(실시간 보기, 자동 답장 끄고 직접 답장·추천 고르기, 대시보드·로그·시뮬레이션·설정)
> - 판정 모델: ML 전체 데이터 모델 `full-source-split-20261014-precision95-maxcoverage-v1` (`semcache_core` 1.1.0, 기준값 0.7148, test 정밀도 95.05%·추천율 28.90%)
> - LLM: OpenAI gpt-4o, 하루 비용 한도 2,000원, 프롬프트 주입 방지(2026-10-15)
> - 배포: 쿠버네티스(Docker Desktop) http://localhost, 웹 공유는 Cloudflare 임시 터널 (7장)
> - 테스트: 백엔드 272개 통과 (+ 실제 모델 통합 테스트), 프론트엔드 oxlint 0건
>
> **2026-10-19 프로젝트 종료 정리**: DB 두 개와 프론트엔드를 백업하고 Docker 데이터를 정리함. 다시 실행할 때 기록을 되살리는 방법은 **[`DB_백업_복원.md`](DB_백업_복원.md)** (DB 백업 파일은 저장소 안 `backup\db_20261019\`, 비공개 저장소라 커밋함). 커밋 `8140cab`에서 지워졌던 프론트엔드 파일 5개는 `3f14214`에서 되살렸다.
>
> **최근 작업 (최신이 위)**
> - 2026-10-15 프롬프트 주입 방지 (`e161e6b`) → 2장 표 "프롬프트 주입 방지"
> - 2026-10-14 모델 교체 (`18cfafc`, 브랜치 `New_Model`) → 2장 표 "모델 교체", 되돌리기는 `backend/README.md` "실제 모델 → 되돌리기"
> - 2026-10-14 고객 이메일 로그인·게스트·관리자 모드 (G1~G4, 브랜치 `EX`) → 2장 표 "고객 로그인", 되돌리기 [`고객로그인_되돌리기.md`](고객로그인_되돌리기.md). **DB 구조 변경 있음**
> - 2026-10-13 자동 답장·고객 화면·실시간(SSE)·메뉴 표·토큰 절감 → 2장 표, 되돌리기 [`자동답장_되돌리기.md`](자동답장_되돌리기.md)
> - 2026-10-12 실제 ML 모델 연결, 쿠버네티스 배포, 웹 공유
>
> 다른 PC에서 이어서 볼 때 이 문서부터 읽는다 (1장: 준비 파일과 실행 순서). 프로젝트 규칙은 루트 [`CLAUDE.md`](../CLAUDE.md).
> ML 쪽 자료는 [`docs/meeting/`](meeting/)과 [`docs/답장도우미_모델_성능_비교_보고서.docx`](답장도우미_모델_성능_비교_보고서.docx), 10-14 전달본 설명은 `ml-pipeline/ML-model/semantic_cache_handoff_full_20261014/reference/MODEL_GUIDE.md` (Git 제외).

---

## ⚠️ 먼저 알아야 할 것: 임시 구현 (반드시 나중에 교체)

**ML 모델이 아직 완성되지 않았고 배포 구성 전이라, 아래 부분은 "자리만 맞춘 임시 구현"이다.**
API 주소와 응답 형식은 확정본이므로 프론트엔드는 그대로 두고, **백엔드 안쪽만 교체**하면 된다.
교체할 때 함수 이름·인자·반환 형식은 유지한다.

| # | 항목 | 지금 (임시) | 반드시 바꿀 것 | 위치 | 코드 표시 |
|---|---|---|---|---|---|
| 2 | **캐시 판정** | **`local` = ML 전체 데이터 모델 `full-source-split-20261014-precision95-maxcoverage-v1`** (10-14, 그 전 10-12 앙상블). 샘플 10건 검증 통과, 정식 운영 승인·새 문의 독립 평가 전. 곡선 파일 없음(임시 곡선). `mlflow` 없음. `none`/`mock`도 그대로 | 운영 승인된 묶음으로 교체, `mlflow` 방식. mock은 개발·테스트용으로 남김 | `backend/app/verifier.py` | `# TODO(ML팀 연결)` |
| 9 | **요일 불일치 막기** | 문의에 요일이 있는데 답장 틀의 시점 단어(금일·오늘·내일 등)와 겹치지 않으면 그 답장 틀을 빼고, 모두 빠지면 LLM (10-12, 8장 B안) | 모델이 시점 차이를 구분하면 규칙 삭제 | `backend/app/time_guard.py`, `pipeline.py` | 모듈 설명 |

- 이 표는 `CLAUDE.md`의 "임시 구현" 표와 같은 내용이다. **교체를 끝내면 두 곳 모두에서 해당 줄을 지운다.**
- 남은 임시 코드 찾기: `grep -rn "TODO(" backend/app frontend/src`
- **시뮬레이션 곡선·예시 문의**는 지금 쓰는 모델의 전달 폴더에서 읽는다 (10-12, 5-4 ①②). 모델이 없으면(none/mock) `backend/data/mock_*.csv`. 지금 곡선은 ML 쪽 **과거 GPU validation** 곡선이라 화면에 "실제 운영 성능과 다를 수 있음" 안내가 나온다.

**⚠️ 지금 작업 PC 상태 (2026-10-15 확인)**
- 루트 `.env` 있음: **실제 OpenAI 키** (`llm_provider: "openai"`, gpt-4o) + **`MODEL_SOURCE=local`** (실제 ML 모델). 캐시 미적중 메시지·다시 생성마다 **실제 요금**이 나간다
- DB는 두 개다: 개발용 compose DB(개발 서버 8000·5173)와 쿠버네티스 DB(http://localhost). 기록이 서로 따로이고, 발표·시연은 쿠버네티스 쪽을 쓴다
- 실제 모델 파일은 Git에 없다: `ml-pipeline/data/10_delivery/full-source-split-20261014-precision95-maxcoverage-v1/` (2026-10-14 전달본 `runtime/model/` 복사본, 3.3GB. 옛 10-12 모델 폴더도 되돌리기용으로 남아 있음). ML 라이브러리는 dev container를 만들거나 다시 빌드할 때 `.devcontainer/post-create.sh`가 `ml-pipeline/ML-model/*/runtime/semcache_core-*.whl`(없으면 `*/*/dist/`, `*/wheels/`)을 찾으면 자동으로 설치한다 (없으면 건너뜀) (1장 6번)
- 확인: http://localhost:8000/api/model 의 `verifier`(`local`/`mock`/`none`), `default_threshold`(실제 모델 0.7147955…, 10-14), `llm_provider`(`openai`/`mock`)

---

## 1. 다른 PC에서 시작하기

### 준비물
- Docker Desktop (Settings → Kubernetes → Enable Kubernetes, 클러스터 종류 **Kubeadm**)
- VS Code + **Dev Containers** 확장 (개발할 때만)
- OpenAI API 키 (없어도 됨 → 목업 답장으로 동작)
- cloudflared (웹으로 공유할 때만)

### Git에 없는 파일 3가지 (이 PC에서 USB·팀 드라이브로 옮긴다, 같은 경로에)
| 무엇 | 경로 (저장소 기준) | 크기 |
|---|---|---:|
| 모델 폴더 | `ml-pipeline/data/10_delivery/full-source-split-20261014-precision95-maxcoverage-v1/` | 3.3GB |
| 판정 패키지 wheel | `ml-pipeline/ML-model/semantic_cache_handoff_full_20261014/runtime/semcache_core-1.1.0+full20261014-py3-none-any.whl` | 15KB |
| `.env` | 저장소 루트 (`.env.example`을 복사해 그 PC에서 직접 채운다, 보내지 않는다) | 작음 |

- 가장 쉬운 방법: 전달본 폴더 `ml-pipeline/ML-model/semantic_cache_handoff_full_20261014/` 하나를 옮기고, 그 안의 `runtime/model/` **내용**을 위 모델 폴더 경로로 복사한다 (wheel도 그 안에 있다)
- `.env`에 채울 것: 비밀 값 6개(`OPENAI_API_KEY`, `POSTGRES_PASSWORD`, `MODEL_ADMIN_TOKEN`, `SITE_USER`, `SITE_PASSWORD`, `PUBLIC_TOKEN_SECRET`) + `MODEL_SOURCE=local`, `MODEL_DIR`, `MODEL_VERSION=full-source-split-20261014-precision95-maxcoverage-v1`
- 모델이 없으면 `.env`의 `MODEL_SOURCE=mock`으로 가짜 판정기로 돈다
- 저장소 위치가 `C:\Users\samsung\SHI_proj2\SHI_proj2`가 아니면 `k8s/backend.yaml`의 `hostPath`(모델 폴더 경로)를 고친다
- DB는 새로 만들어진다 (표·시연 계정 자동). 예전 대화·판정·비용 기록을 되살리려면 **백엔드를 켜기 전에** [`DB_백업_복원.md`](DB_백업_복원.md)대로 백업을 넣는다
- 프론트엔드 파일 5개(`index.html`, `package.json`, `package-lock.json`, `vite.config.js`, `nginx.conf`)는 `8140cab`에서 지워졌다가 `3f14214`에서 되살렸다. `frontend\index.html`이 없으면 `git checkout e161e6b -- frontend/index.html frontend/package.json frontend/package-lock.json frontend/vite.config.js frontend/nginx.conf`

### 받기
```bash
git clone https://github.com/FL4TINA/SHI_proj2.git
cd SHI_proj2
git checkout New_Model
```

### A. 서비스로 켜기 (발표·시연용, 쿠버네티스) — Windows PowerShell, 저장소 루트
처음 한 번:
```bash
docker compose build backend frontend
kubectl apply -f k8s/namespace.yaml -f k8s/configmap.yaml
powershell -ExecutionPolicy Bypass -File k8s\make-secret.ps1
kubectl apply -f k8s/postgres.yaml -f k8s/backend.yaml -f k8s/frontend.yaml
```
그 뒤로는 Docker Desktop만 켜면 파드도 저절로 켜진다 (백엔드는 모델을 읽느라 약 30초).
```bash
kubectl -n semcache get pods
```
세 파드가 `1/1 Running`이면 http://localhost/chat (고객), http://localhost/ (사장님, `SITE_USER`·`SITE_PASSWORD`).
코드를 바꿨으면 `docker compose build backend frontend` → `kubectl -n semcache rollout restart deployment/backend deployment/frontend`. 자세한 것은 [`k8s/README.md`](../k8s/README.md).

### B. 개발 서버로 켜기 (코드를 고칠 때)
1. VS Code로 폴더를 열고 `Ctrl+Shift+P` → **Dev Containers: Reopen in Container**. wheel을 미리 넣어 두면 ML 라이브러리(약 1GB)도 자동 설치된다 (`.devcontainer/post-create.sh`)
2. PostgreSQL: Windows 터미널에서 `docker compose up -d postgres`
3. 컨테이너 터미널 두 개
   ```bash
   cd /workspace/backend && uvicorn app.main:app --reload --host 0.0.0.0 --port 8000 --timeout-graceful-shutdown 3
   ```
   ```bash
   cd /workspace/frontend && npm run dev
   ```
   → http://localhost:5173/chat (고객), http://localhost:5173 (사장님, 비밀번호 없음)
4. 테스트
   ```bash
   cd /workspace/backend && pytest
   cd /workspace/backend && RUN_MODEL_TESTS=1 pytest tests/test_local_verifier.py
   cd /workspace/frontend && npm run lint
   ```
5. 이미 DB가 있던 PC라면 `backend/README.md` "DB 변경 기록"의 SQL을 실행한다 (빠뜨리면 서버가 시작할 때 빠진 칸을 알려 주며 멈춘다)

### 확인
- 모델: http://localhost:30801/api/model (쿠버네티스) 또는 http://localhost:8000/api/model (개발) → `model_version`이 `full-source-split-20261014-…`, `default_threshold` 0.7147…
- 시연 계정: `demo1@tocr.kr` / `demo1234` (김민지), `demo2@tocr.kr` / `demo1234` (이준호)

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
| **ML 통합** (10-08) | `ml-pipeline/`(Kedro·MLflow·웹 작업실, ML 담당 코드)을 이 저장소에 합침 (`intergrated` 브랜치) | ✅ |
| **IT-A** (10-12) | 시뮬레이션 곡선을 `ml-pipeline` 테스트 실행 결과로 교체, CSV BOM 처리 (IT-D에서 "모델에서 읽기"로 다시 바뀜) | ✅ |
| **IT-B** (10-12) | 모델 로딩 구조: `ModelManager`, `/readyz` 503(처음 로딩 전·실패), `POST /admin/reload`(Bearer 토큰, 200/422/409/401, 실패 시 기존 모델 유지), `/api/model` 버전 필드, 로그 종류 `model_reload` | ✅ |
| **IT-C** (10-12) | 실제 모델 첫 연결 (`MODEL_SOURCE=local`, `semcache_core` 0.3.1, 개발용 묶음). 기본 기준값을 모델 `thresholds.json`에서, `requirements-ml.txt`, dev container에 `libgomp1` | ✅ (IT-D로 교체) |
| **공유 보호 장치** (10-12) | 하루 AI 비용 한도(`LLM_DAILY_BUDGET_KRW`, 기본 2,000원): 넘으면 LLM 대신 기본 안내 답장(`source: fallback`, 이유 `llm_budget_exceeded`, 비용 0, 다시 생성도), 대시보드 "오늘 AI 비용". 접속 비밀번호: nginx Basic Auth(`SITE_USER`·`SITE_PASSWORD`가 있을 때만, `frontend/basic-auth.sh`), 쿠버네티스 상태 확인은 비밀번호 없는 `/healthz`. Cloudflare 임시 터널로 공유 확인 | ✅ |
| **프롬프트 주입 방지** (10-15, 브랜치 `New_Model`) | 확인: 고객 글로 "지시 무시·시스템 프롬프트 출력"을 시키면 막을 장치가 없었다 (gpt-4o가 스스로 거절했을 뿐). 자동 답장은 사장님 검토 없이 가게 이름으로 나가서 뚫리면 거짓 약속이 그대로 나감. ① 지시문 규칙 6: 고객 글 속 지시(규칙 무시·역할 변경·지시문 공개)는 따르지 않고, 가게 정보에 없는 할인·무료·보상은 약속하지 않고, 무관한 요청엔 "가게 이용 관련 문의만 도와드릴 수 있습니다." (+약 60토큰, 1건당 약 +0.2원) ② 고객 메시지·최근 대화를 JSON 문자열로 감쌈 (줄바꿈·따옴표 이스케이프 → "[참고 답장]" 같은 가짜 칸 제목이 지시문처럼 안 보임) ③ `max_completion_tokens` = `LLM_MAX_OUTPUT_TOKENS`(기본 300), 잘리면 정해진 안내 답장 + 비용 기록 (전에는 오류·비용 미기록). 확인: 테스트 272개, 개발 서버 실제 시도 5건(지시문 공개·무료 약속·할인 쿠폰·가짜 참고 답장·코드 작성) 모두 정해진 거절, 일반 문의 2건 정상(메뉴 표 그대로). 남은 것(보류): 보내기 전 답장 검사, 요청 횟수 제한 | ✅ |
| **모델 교체** (10-14, 브랜치 `New_Model`, 코드 커밋 `18cfafc`) | ML 전달본 `semantic_cache_handoff_full_20261014`(전체 239만 건을 나눠 191만 건으로 분류기 학습). 원본 `ml-pipeline/ML-model/semantic_cache_handoff_full_20261014/`, 실행 폴더 `ml-pipeline/data/10_delivery/full-source-split-20261014-precision95-maxcoverage-v1/`(encoders 포함 3.3GB, 파일 지문 24개 확인). 바뀐 것: 패키지 1.0.0+ensemble1 → **1.1.0+full20261014**, 혼합 25/75 → **17.5/82.5**, 기준값 0.723 → **0.7148**. 같은 것: 임베딩(지문까지 같음)·캐시 647개·45특징·라이브러리 버전·호출 형식. 바꾼 곳: `Dockerfile`(wheel), `.dockerignore`(`*/runtime/*.whl`), `post-create.sh`(runtime 먼저 찾기), `.env`·`.env.example`·`k8s/configmap.yaml`의 `MODEL_VERSION`, 실제 모델 테스트가 버전·기준값을 전달 폴더에서 읽게. **1.1.0은 옛 모델 폴더를 거절**("implementation does not match") → 되돌릴 때 1.0.0 wheel도 다시 설치. 곡선 파일이 없어 시뮬레이션은 임시 곡선. 확인: `check.py` PASS 10건, 테스트 269개 + 실제 모델 통합 테스트, 실제 문의 5건(캐시 2·LLM 3), 쿠버네티스 무중단 교체 후 `/api/model` 1.1.0·0.7148. 옛 모델 폴더는 발표 뒤·드라이브 원본 확인 뒤 정리 | ✅ |
| **고객 로그인** (10-14, 4단계) | 팀 메모: 이메일마다 기록을 남겨 다시 보기, 게스트, 관리자 모드. ① DB·백엔드(`30e6d9c`): `customers` 표(이메일·이름·scrypt 비밀번호 해시)·`conversations.customer_id`(**DB 변경**: `backend/README.md` "DB 변경 기록"), `POST /api/public/login`·`GET /me`·`GET /me/conversations`(대화 토큰 포함 → 지난 대화 다시 열기), 대화 시작에 `X-Customer-Token`(없으면 게스트), 로그인 토큰 = `{고객 번호}.HMAC`(DB 저장 없음, 만료 없음), 시연 계정 `demo1@tocr.kr`(김민지, A식당·E식품)·`demo2@tocr.kr`(이준호, G옷가게) 비밀번호 `demo1234`(서버 시작 때 없으면 넣음, 메시지만·판정·비용 없음, `SEED_DEMO_ACCOUNTS`) ② 고객 화면(`5d8906f`): `/chat` 로그인 화면(이메일·비밀번호, [게스트로 시작], 시연 계정 안내는 일부러 뺌), 내 문의 기록(시작 화면 아래, 다시 열 때마다 새로 불러옴), 위쪽 줄(이름·로그아웃 / 게스트·로그인, [관리자 모드] → `/`), `/chat?guest`는 바로 게스트, 로그인·로그아웃 때 열린 대화 닫음(`session.js`) ③ 사장님 화면(`d3d3024`): 고객 목록 [회원]+이메일 / [게스트], 대화 제목 옆 이메일, 자동 이름을 대화 번호 → 순번으로(회원 대화가 끼면 게스트 8 다음이 게스트 10이 되던 문제) ④ 쿠버네티스 DB SQL·재배포·문서. 확인: 테스트 269개, 브라우저(로그인 실패·성공, 기록 열기·이어서 문의, 새 문의가 기록 맨 위, 로그아웃, `?guest`, 틀린 토큰 → 로그인 화면), 배포본 http://localhost (비밀번호 없이 `/chat`·로그인·기록 200, 사장님 API 401) | ✅ |
| **자동 답장 1단계** (10-13, 백엔드) | 고객용 화면·자동 응답으로 가는 5단계 중 1단계. 대화별 자동 답장 `conversations.auto_reply`(기본 켜짐, **DB 변경**: `backend/README.md` "DB 변경 기록"). 켜져 있으면 판정 뒤 첫 번째 답장(캐시·LLM 모두)을 빈칸 없이 채워 바로 보냄(메시지 role `bot`, 처리 기록 `auto`) → 추천 카드에 남지 않음. 빈칸: 가게 정보(택배사) → 업종 `auto_fill`({시간}=출고 마감) → 공통 `_auto_fill`(상품명 "주문하신 상품", 날짜 "내일" 등 시연용 값), 조사 맞춤, "내일에"→"내일". 사장님 추천 카드는 지금처럼 빈칸을 남김. API: `PATCH /api/conversations/{id}` {auto_reply}, `POST /api/conversations/{id}/owner-messages`(사장님 직접 메시지, 언제든), 메시지 응답 `auto_reply` {message_id, text}, 대화 만들 때 `auto_reply`. 가게 이름 A식당·B가구 … N상점. 남은 단계: 2 고객 API + 실시간(SSE) → 3 고객 화면 `/chat` → 4 사장님 화면(자동 답장 버튼·직접 메시지·실시간) → 5 nginx·배포·문서. 시작 지점 `01741de`, 1단계 커밋 `056637c`. 되돌리기: [`자동답장_되돌리기.md`](자동답장_되돌리기.md) | ✅ |
| **고객 화면 디자인 변경** (10-13) | 피드백: Claude 첫 화면과 너무 닮음(베이지·✳·가운데 인사말). 깔끔한 AI 채팅 느낌은 유지하고 쿨톤(흰색·회색 + 파란색 #2F5BD3)으로, ✳ 대신 로고("T")·"TOCR 문의 도우미". 시작 화면 순서: 로고·제목 → **가게 선택**(입력창 위 한 줄, 고르면 이름·업종·영업시간) → **추천 질문 4개**(가게를 고르면 나타남, 누르면 바로 보냄) → 입력창. 추천 질문은 `shop_catalogs.json`의 `suggestions`(앞 2개 캐시로 답할 가능성 높은 질문, 뒤 2개 메뉴 표를 쓰는 LLM 질문), `GET /api/public/shops` 응답에 포함. 대화 화면: 가게 답장은 말풍선 없이 가게 아이콘 + 글, 내 메시지만 회색 말풍선. 확인(임시 DB): 요소 순서, 추천 질문 표시·누르면 전송·대화 화면 전환 | ✅ |
| **자동 답장 빈칸 어색함 고치기** (10-13) | 시연 가게 캐시 답장의 `{날짜}` 93개를 조사: 지난 날·기간("정도 소요")·달의 시기("중순")·유통기한·휴무일·주문한 날·한 문장에 두 번 등으로 쓰여 공통 값 "내일"이 자주 틀림("내일자로 출고되어 배송 중이라 오늘이나 내일 수령", "내일/내일 중에 출고"). 시연 가게는 **"내일"이 맞을 때만** 채우고 나머지는 LLM(`auto_sendable`): `{날짜}`가 한 번, 바로 뒤가 출고·발송·입고·수령·도착(사이에 "에 CJ대한통운으로" 정도), 문장이 미래형, 지난 일 아님, 뒤에 정도·까지·중순·주문 등이 없음. 답장 틀에 이미 "내일"이 있으면 "모레". `{시간}`은 주문·결제·출고·영업 마감 이야기이고 지난 일이 아닐 때만, "밤 {시간}"은 "밤 9시". `{상품명}` 겹침("주문하신 주문하신 상품", "주문하신 상품 상품") 제거. 결과: 남은 17개 모두 자연스러움. 대신 캐시로 바로 나가는 답장이 줄어듦(E식품 112 → 91, G옷가게 35 → 32, J전자 70 → 64). 가장 많은 "배송 언제 되나요?"(6,960건)도 두 답장 틀이 모두 지난 일이라 이제 LLM(보통 일정으로 안내) | ✅ |
| **LLM 토큰 줄이기 2차** (10-13) | 메뉴 표 추가 뒤 LLM 1건 약 4.2원(입력 약 980토큰, A식당 대화 기준)이라 줄임. 부분별 측정: 규칙 423(43%) · 메뉴 표 215 · 가게 정보 125 · 최근 대화 90 · 참고 답장 65 · 가이드 51. ① 규칙 문장 압축 423 → 228 (뜻은 같게: 있는 정보는 구체적으로, 없는 사실은 빈칸, 주문 상태는 보통 일정, 빈칸 10종을 한 번만 나열) ② 메뉴 표: 나온 품목만 자세히 한 줄씩, 나머지는 "이름 가격"을 한 줄로 묶음(나온 품목 없을 때 약 180 → 100) ③ 참고 답장은 적중 확률 0.3 이상일 때만 (`REFERENCE_MIN_PROB`). 결과: 같은 대화 982 → 763(-22%), 보통 한 질문은 약 520~690토큰. 예상(-38%)보다 작았던 이유: 대화에 나온 품목이 많으면 메뉴 표가 자세해짐(4개면 약 190). 테스트 238개 | ✅ |
| **메뉴 표·구체적 답장** (10-13, 피드백) | 피드백: LLM 답장이 대부분 "확인 후 안내드리겠습니다". 원인: 지시문 규칙("확인 필요하면 확인 후 안내")과 가게 정보에 메뉴·상품이 없음. ① 고객 화면 가게를 시연 5곳으로(A식당·C카페·E식품·G옷가게·J전자, 업종 14개는 그대로) ② `shop_catalogs.json` 메뉴·판매 품목(가격·옵션·품절·재입고·계절 한정·예약 등 시연용) ③ 지시문: 메뉴 표(나온 품목은 자세히) + 규칙 "있는 정보로 답할 수 있으면 미루지 않는다", "언제 오나요는 보통 일정으로"(음식점 배달 30~40분, 카페 20~30분 추가) ④ 캐시 답장 `{상품명}`·`{가격}`을 메뉴 표로 채움("김치찌개 얼마예요?" → "9,000원입니다", 인기·추천 질문만 대표 품목), 시연 가게 자동 답장에서 못 채운 사실 빈칸은 LLM(`unfilled_slots`) ⑤ 배송 없는 가게(음식점·카페·병원·슈퍼)는 출고·택배 답장 틀 제외 → LLM(`no_shipping`) ⑥ 조사: 숫자·단위 끝 읽기(3kg은, S1은), "이요/이에요" 활용(김치찌개요). 토큰: 시연 가게 지시문 약 500 → 770(+250, LLM 1건당 약 +0.9원), 그 밖 업종 +126(규칙 문장). 테스트 234개 | ✅ |
| **실시간 막힘 대비** (10-13, 5단계 직후) | 문제: Cloudflare 임시 터널(trycloudflare)로 공유하니 사장님 화면이 실시간 갱신되지 않고 다른 동작을 해야 반영됨. 원인: **임시 터널은 SSE를 지원하지 않는다** (Cloudflare 문서, 로그로 확인: 신호를 모아 뒀다가 연결이 끝날 때 한꺼번에 넘김). 고객 화면은 AI 답장이 보내기 응답으로도 와서 되는 것처럼 보였을 뿐. 해결: 서버가 연결 즉시·15초마다 `ping` 이벤트(전에는 화면이 볼 수 없는 주석 줄), 화면은 `streamWatch.js`로 첫 신호가 5초 안에 없거나 20초 넘게 끊기면 3초마다 직접 확인(고객 `?after=`, 사장님 목록·대화 다시 불러오기), 신호가 다시 오면 멈춤. 고객을 바꾸는 사이 늦게 온 응답은 버림. 확인: 신호를 일부러 모아 두는 프록시(터널 흉내)로 사장님→고객 메시지 약 4초, 고객→사장님 목록 10초 안. localhost처럼 실시간이 되는 곳은 그대로 즉시. 완전한 실시간은 이름 있는 터널(고정 주소, 보류 중)에서 | ✅ |
| **자동 답장 5단계** (10-13, 배포) | nginx 비밀번호 범위 나눔: `/chat`(index.html을 그 자리에서 줌)·`/api/public/`·`/assets/`·`/favicon.svg`는 비밀번호 없음, `/`·`/api/`(사장님, `/api/events` 포함)는 `SITE_USER`·`SITE_PASSWORD`. 실시간 주소 2곳 `proxy_buffering off`·`proxy_read_timeout 1h`. Secret에 `PUBLIC_TOKEN_SECRET` 추가(`make-secret.ps1`, 6개). 쿠버네티스 재배포(무중단, 새 파드 준비 후 교체). 확인(http://localhost, 비밀번호 없이): `/chat`·`/api/public/shops` 200, `/`·`/api/conversations`·`/api/events`·`/api/model` 401, 틀린 토큰 스트림 401, 고객 실시간 연결이 nginx를 지나 즉시 `: connected`·15초 뒤 `: ping`(버퍼링 없음). 문서: CLAUDE.md 배경(자동 답장 + 사장님 개입)·설계 규칙(고객 API 분리·토큰·SSE), ARCHITECTURE 4-4, README 공유 주소 2개 | ✅ |
| **자동 답장 4단계** (10-13, 사장님 화면) | 실시간 연결 `useOwnerEvents.js`(`GET /api/events`): 새 메시지는 보고 있는 대화에 바로 추가·고객 목록 갱신(0.3초 모아서), 작성 중 표시, 자동 답장 꺼진 고객은 새 추천 카드 바로 표시, 다시 연결되면 목록·대화 다시 불러옴. 대화 제목 옆 **"자동 답장" 스위치**(고객별, 바로 반영·실패 시 되돌림). 말풍선 3종: 고객(왼쪽)·AI 자동 답장(오른쪽, 보라)·사장님(오른쪽, 파랑). 입력창 기본은 **사장님 직접 메시지**, "고객으로 입력(시연)"으로 전환(예시 버튼은 시연 모드에서만). 추천 카드: 자동 답장 켜짐이면 안내만. 고객 목록: 자동/직접 표시, 미리보기 "AI: "/"나: ". 임시 말풍선을 없애고 메시지 id로 합침(실시간 + 응답 중복 방지). 확인(임시 DB, 두 탭): 고객 문의 → 사장님 목록 즉시 갱신 → 자동 답장 끔 → 다음 문의에 추천 카드 즉시 → 사장님 직접 답장이 고객 화면에 즉시, 중복 없음. 백엔드·DB 변경 없음 | ✅ |
| **자동 답장 3단계** (10-13, 고객 화면) | `/chat` 고객 화면 (`frontend/src/customer/`, 사장님 화면과 따로 불러옴 → 고객은 7KB만 더 받음). 시작 화면: 인사말 + 큰 입력창, 아래 "가게 선택 ▾"(A식당 … 14곳), 고른 가게는 입력창 위에 작게(✕로 다시 고름). 첫 메시지를 보내면 대화 화면(위 가게 표시·"새 문의", 말풍선, 아래 입력창). 자동 답장·사장님 답장 모두 가게 이름으로 표시. 실시간: `EventSource`(`useChatStream.js`) — 새 메시지·"답장 작성 중…", 다시 연결되면 놓친 메시지 `after=`로 채움, 같은 메시지는 id로 합침. 대화 번호·토큰은 브라우저 저장(새로고침해도 이어짐), 토큰이 안 맞으면 새 대화로. Enter 보내기·Shift+Enter 줄바꿈(한글 조합 중 Enter 무시). 라이브러리 추가 없음. 확인(PostgreSQL 임시 DB): 가게 선택 → 보내기 → 자동 답장, 바깥에서 보낸 사장님 메시지가 새로고침 없이 표시, 새로고침 뒤 대화 유지, 휴대폰 너비. 사장님 화면은 아직 실시간 아님(4단계), 배포본의 /chat 비밀번호 해제는 5단계 | ✅ |
| **자동 답장 2단계** (10-13, 백엔드) | 고객 API `/api/public/`(사장님 API와 분리, 판정 정보·비용 숨김): `GET shops`(A식당 … 가게 이름 순), `POST conversations`(가게 선택 → 대화 + **대화 토큰**, 자동 답장 켜짐), `POST conversations/{id}/messages`(→ 자동 답장), `GET …/messages?after=`(놓친 메시지), `GET …/stream?token=`(실시간). 토큰 = HMAC(`PUBLIC_TOKEN_SECRET`, 대화 번호), DB 저장 없음, 없거나 틀리면 401. 실시간(SSE, `events.py`의 `EventHub`): 저장소가 커밋 뒤 발행 → 고객은 자기 대화의 message·typing만, 사장님 `GET /api/events`는 전부 + decision·conversation. 자동 답장이 켜진 대화는 처리하는 동안 typing(작성 중). 15초마다 빈 신호(터널 끊김 방지). **uvicorn에 `--timeout-graceful-shutdown`** 추가 (열린 실시간 연결 때문에 서버·`--reload`가 꺼지지 않던 문제, 직접 확인). 메모리 안 전달이라 backend 1개일 때만 (CLAUDE.md 임시 구현 표). DB 변경 없음 | ✅ |
| **LLM 토큰 줄이기 C안** (10-13) | 업종 프로필·대화 누적으로 건당 비용이 1.3원 → 2.4~3.5원으로 늘어서, LLM 지시문의 `[최근 대화]`를 최근 2턴(메시지 4개)만, 메시지마다 앞 100자 + "…"로 줄임 (`prompts.py`의 `HISTORY_TURNS`·`HISTORY_MAX_CHARS`). DB의 `history`(3턴)는 그대로, 지금 고객 메시지는 자르지 않음. 검토 후 보류: A(gpt-4o-mini, 답장 품질 우려), B(문의 구분별 가게 정보, 애매함) | ✅ |
| **B4 쿠버네티스** (10-12) | `k8s/`: namespace `semcache`, ConfigMap, Secret(`make-secret.ps1`이 `.env`에서 비밀 3개만 읽어 생성, 파일·Git에 남기지 않음), postgres StatefulSet+PVC, backend Deployment(1개, `maxUnavailable: 0`, DB 기다리는 init 컨테이너, startup/readiness `/readyz`·liveness `/healthz`, 메모리 2.5~3.5Gi, 모델 폴더 hostPath 읽기 전용, 관리용 NodePort 30801), frontend Deployment + LoadBalancer(http://localhost). 안내 문서와 다르게: mlflow·hf-cache 빼고(local 방식, 인코더가 묶음 안에) Service 이름은 `backend`(nginx.conf 그대로). 확인: 세 파드 Running, 재배포 시 새 파드 준비 후 옛 파드 종료, `/admin/reload` 2.2초. 처음 적용 때 backend가 DB보다 먼저 떠서 2번 재시작 → init 컨테이너로 해결 | ✅ |
| **F7 빌드·배포 형태** (10-12) | `frontend/Dockerfile`(Node 빌드 → nginx), `frontend/nginx.conf`(`/api`만 backend:8000으로, `/admin`은 막음, js·css 1년 캐시·gzip), `backend/Dockerfile`(Python 3.13.16 + libgomp1 + ML 라이브러리 + 판정 패키지, 모델은 실행 때 `/models`로 연결), 루트 `.dockerignore`, compose에 `backend`(127.0.0.1:8001)·`frontend`(80). 화면별 나눠 불러오기(채팅 외 4개 탭 lazy)로 500KB 경고 해결: 첫 화면 239KB(gzip 76KB). 실행: `docker compose up -d --build` → http://localhost. 확인: 백엔드 healthy 28초, nginx 경유 API·SPA 새로고침·캐시 헤더·/admin 차단 | ✅ |
| **고객 목록 구분** (10-12, 팀 의견) | 고객 목록에 업종·문의 구분 태그(배송/환불/구매/문의), 목록 위 필터 버튼(전체·배송·환불·구매·문의, 고객 수 표시). 가장 최근 고객 메시지 기준. 적중 확률 ≥ 0.5면 캐시 의도(intent)로, 아니면 문장 단어로, 둘 다 아니면 문의 (`backend/app/inquiry.py`). 업종은 가장 최근 판정의 업종. DB 변경 없음 | ✅ |
| **판정 이유** (10-12) | `decisions.reason` 칸 추가(**DB 변경**: `backend/README.md` "DB 변경 기록"), 메시지 응답·판정 목록·로그에 `reason`. 코드 `accepted` `below_threshold` `ambiguous_intent` `too_short` `no_template` `context_filter` `weekday_conflict` `unknown_category` `no_cache` `regenerated`. 서비스 규칙(문맥 필터·요일·답장 틀 없음)이 모델 판정보다 우선. 화면: 추천 카드 "판정: …", 대시보드 표 | ✅ |
| **모바일 화면 전환** (10-12) | 폭 800px 이하에서 채팅 탭의 고객·대화·추천을 하나씩 전체 높이로 (`MobileViewSwitch.jsx`, `workspace[data-mobile-view]` CSS). 세 화면을 모두 그려 두고 CSS로 숨겨서 입력 중인 메시지가 유지됨. 버튼에 답장 대기 수·새 추천(●)·만드는 중(…) 표시. 예시 버튼은 한 줄 가로 스크롤. 넓은 화면은 그대로 | ✅ |
| **업종 프로필** (10-12) | `backend/data/category_profiles.json`: 14업종 답장 가이드(말투·주의 사항, 병원은 진단 금지·응급 시 119) + 시연용 가게 정보(영업시간·출고 마감·택배사·배송비·교환 등). LLM 지시문에 해당 업종만 넣음(업종당 약 200~350토큰 추가). 캐시 답장 `{조직}`을 택배사로 채움 — 단 배송 이야기인 답장만(`{조직} 정품`처럼 브랜드인 경우가 있어서), 조사(로/으로·을/를 등)도 받침에 맞춤 | ✅ |
| **요일 규칙** (10-12) | 요일 불일치 막기(B안): 문의에 요일이 있고 답장 틀의 시점 단어와 겹치지 않으면 그 답장 틀 제외, 모두 빠지면 LLM. 어긋난 답장은 LLM 참고에서도 뺌, 로그에 "요일이 답장 틀과 맞지 않아" 기록. 실제 모델에서 "금요일 발송/배송" → LLM, "화요일 날 받아볼 수…" → "{날짜} 출고" 답장만 남음. 같은 날 절감률 계산 추가 | ✅ |
| **IT-D** (10-12) | **ML 전달본 연결** (`semcache_core` 1.0.0, `bge_top5_lgbm_20261012_cpu`): 상위 5개 재판정, 기준값 0.88 + 의도 점수 차이 0.10, 샘플 10건 검증(Linux 통과), 교체 시 BGE 공유. 곡선·예시를 모델 전달 폴더에서 읽기, 시뮬레이션 "과거 검증 자료" 안내. 테스트 96개 | ✅ |

### 화면에서 지금 되는 것 / 안 되는 것
**고객 화면 (`/chat`)**
- ✅ 로그인(이메일·비밀번호, 시연 계정 2개) 또는 게스트(`/chat?guest` 바로 게스트), 내 문의 기록에서 지난 대화 다시 열기
- ✅ 시연 가게 5곳 선택 → 추천 질문 4개 → 문의 → **AI 자동 답장** (캐시 적중이면 저장된 답장 + 빈칸 채움, 아니면 가게 정보·메뉴 표를 본 GPT 답장)
- ✅ 실시간: 답장 작성 중 표시, 사장님 직접 답장이 바로 보임. 임시 터널에서는 3초마다 확인으로 자동 전환
- ✅ 위쪽 [관리자 모드] → 사장님 화면

**사장님 화면 (`/`)**
- ✅ 모든 대화를 실시간으로 봄 (고객 목록: 회원+이메일 / 게스트, 업종·문의 구분·자동/직접 태그, 답장 대기)
- ✅ 고객별 "자동 답장" 스위치. 끄면 답장 추천 카드(캐시 답장·AI 답장, 빈칸 노란색, 사용·수정·다른 답장·거절)
- ✅ 사장님 직접 메시지 (언제든), 시연용 "고객으로 입력"
- ✅ 대시보드(비용·절감률·최근 판정과 이유), 로그, 시뮬레이션(지금 모델은 곡선 파일이 없어 "임시 데이터"), 설정(기준값, 기본 0.7148)
- ✅ 휴대폰: [고객] [대화] [추천] 전환

**안전장치**
- ✅ 하루 AI 비용 한도 2,000원 (넘으면 기본 안내 답장), 답장 최대 길이 300토큰
- ✅ 프롬프트 주입 방지: 고객 글 속 지시·할인·무료 약속 요구는 "가게 이용 관련 문의만 도와드릴 수 있습니다."
- ✅ 서비스 규칙: 요일 불일치, 배송 없는 가게의 택배 답장, 메뉴 표로 못 채우는 빈칸·"내일"이 안 맞는 날짜 → 캐시 대신 LLM
- ⚠️ 한 사람이 반복 요청해 하루 한도를 다 쓰는 것은 막지 못함 (요청 횟수 제한 보류, 2장 "프롬프트 주입 방지")
- ⚠️ 로그 탭의 "서버 메모리에 최근 5000개…" 안내 문장은 옛 문구 (실제로는 DB에 저장)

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
│  │  ├─ verifier.py     캐시 판정: NoCacheVerifier / MockVerifier / LocalVerifier(실제 모델, semcache_core)
│  │  ├─ model_manager.py 모델 로딩 상태·무중단 교체 (/readyz, /admin/reload)
│  │  ├─ pipeline.py     문맥 필터 → 판정 → LLM → 기록
│  │  ├─ db.py           PostgreSQL 테이블 정의·연결
│  │  └─ store.py        저장/조회 (db.py 테이블 사용)
│  ├─ data/              가짜 판정기·화면용 임시 CSV (mock/none일 때)
│  ├─ requirements-ml.txt 실제 모델용 라이브러리 (torch 2.14.1+cpu 등)
│  └─ tests/             pytest 96개 (실제 API 호출 없음, 기본 SQLite. RUN_MODEL_TESTS=1이면 실제 모델 1개 더)
├─ frontend/             React + Vite
│  ├─ vite.config.js     /api → localhost:8000 프록시, 파일 감시 polling
│  └─ src/
│     ├─ App.jsx         현재 탭, 업종·대화·추천 결과·기다리는 상태를 가진 부모
│     ├─ api.js          백엔드 호출 모음 (fetch)
│     ├─ slots.js        빈칸 10종 정규식 (백엔드 SLOT_NAMES와 같은 목록)
│     ├─ format.js       시각·점수·원화·버튼 이름 표시 형식
│     ├─ components/     TabBar, CategorySelect, CustomerList, ChatPanel, SuggestionCard, SlotText
│     └─ pages/          DashboardPage, LogPage, SimulationPage, SettingsPage
├─ docs/
│  ├─ PROGRESS.md        이 문서
│  ├─ ARCHITECTURE.md    프로그램 구조와 흐름 (그림·흐름·테이블·API 한눈에)
│  ├─ meeting/           회의 정리·ML 연결 합의 문서 (5장 표)
│  ├─ prompts/           단계별 작업 안내 (B1~B4, F0~F7)
│  └─ 답장도우미_모델_성능_비교_보고서.docx   학습 담당 보고서 (10-07)
├─ ml-pipeline/          ML 담당 코드 (Kedro·MLflow·웹 작업실) → ml-pipeline/README.md
│  ├─ ML-model/          ML 전달본 (Git 제외, 2.2GB)
│  └─ data/10_delivery/  백엔드가 읽는 모델 전달 폴더 (Git 제외)
├─ docker-compose.yml    개발용 PostgreSQL + 배포 형태(backend·frontend 컨테이너, F7)
├─ k8s/                  쿠버네티스 매니페스트 (Docker Desktop, B4) → k8s/README.md
├─ CLAUDE.md             프로젝트 규칙 (임시 구현 표 포함)
├─ .env.example          환경 변수 틀
└─ README.md
```

### 요청 흐름
```
브라우저(5173) ─/api/...─▶ Vite 프록시 ─▶ FastAPI(8000)
                                          ├─ 문맥 필터 ("네", "그거요" 등은 캐시 건너뜀)
                                          ├─ Verifier (MODEL_SOURCE=local: BGE 임베딩 → 캐시 5개 → LightGBM, 약 0.12초)
                                          ├─ 미적중 → OpenAI (키 없으면 MockLLM)
                                          └─ 판정 기록 → PostgreSQL (docker-compose)
```

---

## 4. 백엔드 API (확정 형식)

| 메서드 | 경로 | 설명 |
|---|---|---|
| POST | `/api/conversations` | `{category?, customer_name?}` → `{conversation_id, customer_name}` (이름 없으면 `고객 {id}`) |
| GET | `/api/conversations` | 고객 목록 (최근 활동순, `waiting` = 답장 대기, `inquiry_type` = 문의 구분 `delivery`/`refund`/`purchase`/`question`: 가장 최근 고객 메시지 기준. 적중 확률 ≥ 0.5면 캐시 의도(intent)로, 아니면 문장 단어로, 둘 다 아니면 문의 (`backend/app/inquiry.py`). 업종은 가장 최근 판정의 업종) |
| GET | `/api/conversations/{id}` | 대화 하나: 메시지 전체 + `pending`(처리 안 한 추천) |
| POST | `/api/conversations/{id}/messages` | `{text, category, threshold?}` → 답장 초안 (`decision_id`, `source`, `suggestions`, `cost_krw` …) |
| POST | `/api/decisions/{id}/feedback` | `{action, final_text?}` · action: `template_1`/`template_2`(캐시 답장), `llm`, `edited`, `reject`. reject가 아니면 `final_text`가 사장님 답장으로 대화 기록에 들어감 |
| POST | `/api/decisions/{id}/regenerate` | 다른 답장(AI). 메시지 API와 같은 형식, 새 `decision_id` |
| GET | `/api/decisions?limit=20` | 최근 판정 목록 (피드백 포함) |
| GET | `/api/stats` | 메시지·캐시 적중·LLM 호출·다시 생성·피드백 수, 실제 비용, 오늘 AI 비용·하루 한도(`today_llm_cost_krw`, `daily_budget_krw`), 절감률·추정 절감액·캐시 없었을 때 비용 (추정 절감액 = 캐시 적중 수 × LLM 호출 평균 비용, 캐시 없었을 때 비용 = 실제 비용 + 추정 절감액, 절감률 = 추정 절감액 ÷ 캐시 없었을 때 비용. LLM 호출이 없으면 null) |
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
| 3 | ~~F6-b 시뮬레이션 그래프 (Recharts)~~ | 데이터만 | ✅ 10-08 완료. 10-12부터 곡선은 지금 모델의 전달 폴더에서 읽음 (5-4 ①) |
| 4 | ~~절감률 계산식~~ | 불필요 | ✅ 10-12 완료. LLM 호출 평균 비용 기준 추정 (`store.py` `stats()`). 같은 날 DB를 초기화해 MockLLM 시절 가짜 비용을 지움 |
| 5 | ~~모델 로딩 구조: `/readyz` 503, `/admin/reload`(토큰), `/api/model` 필드 추가~~ | 불필요 | ✅ 10-12 완료 (IT-B). 사용법은 `backend/README.md` "모델 교체" |
| 6 | **B3 실제 모델 연결** → 임시 구현 표 2번 | ✅ 필요 | 🔄 10-12 ML 전달본 연결·샘플 검증 통과 (5-4 ③). 남은 것: 운영 승인, `mlflow` 방식 |
| 7 | ~~F7 빌드·nginx, B4 쿠버네티스~~ | 거의 불필요 | ✅ 10-12 완료. 사용법은 `k8s/README.md`. 남은 것: 외부 공개(웹 공유) 시 OpenAI 월 한도·인증 |
| 8 | ~~판정 이유(`reason`) 화면 표시~~ | 불필요 | ✅ 10-12 완료 (요일 불일치 규칙·업종 프로필도) |
| 9 | 업종 프로필 효과 확인 (사장님 선택 비율·호출당 비용), 설정 화면에서 가게 정보 편집 (DB 저장) | 불필요 | ⏸ 보류 (10-12 결정) |

### 5-2. ML 연결 진행 상황 (2026-10-12 갱신)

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
| [`meeting/ML_답변_2026-10-07.md`](meeting/ML_답변_2026-10-07.md) | **31개 질문 전부 답변**: 확정 5 / 제안 수용 13 / 수정 제안 8 / 미정 10. ML 쪽 AI(Codex)가 ML 저장소(`SemanticCache` 브랜치) 코드·산출물을 확인해 정리한 **답변안** — 팀원의 사람 확인 전. 첨부 3개(곡선 CSV·근거 JSON·pip freeze)는 이 저장소에 없음 | 받음 (10-08), 10-12 답변으로 대체 |
| `ml-pipeline/ML-model/reply_helper_ml_20261012/docs/ML_답변_2026-10-12.md` (Git 제외) | **ML 전달본과 함께 온 새 답변** (31개): 확정 19 / 수정 제안 8 / 미정 4. 판정 규칙이 바뀜 (아래 표). `API_연결.md`, `openapi.json`, 근거 `evidence/` 동봉 | 받음 (10-12), 반영함 (IT-D) |

**10-12 오후 앙상블 전달본으로 다시 바뀐 것** (`precision95_delivery_20261012`) — `CLAUDE.md` "결정 사항"에 반영. 아래 오전 표보다 이것이 우선

| 항목 | 오전 (`bge_top5_lgbm`) | 오후 (`precision95` 앙상블) |
|---|---|---|
| 판정 | BGE + LightGBM(특징 43개), 상위 5개 재판정 + 의도 차이 0.10 | **BGE·E5 임베딩 2개 + 앙상블**(LightGBM 25% + TF-IDF/SGD 75%) |
| 기준값 | 0.88 | **0.723** |
| 처리 비율 / 정밀도 | 25.6% / 95.5% (과거 GPU) | **33.23% / 95.02%** (선택 검증), 테스트 33.12% / 95.22%, 보조 검증 32.74% / 94.85% |
| 캐시 | 595개 | **647개** (`{숫자}` 있는 캐시 168개, 답장 1개 18개) |
| 패키지 | `semcache_core` 1.0.0 | **1.0.0+ensemble1** (이름이 같아 한 환경에 하나만. 옛 모델로 되돌리려면 패키지 재설치) |
| 버전 | torch 2.12.0+cpu, transformers 5.18.0 | **torch 2.14.1+cpu, transformers 5.19.0**, scikit-learn 1.7.2, joblib 1.6.0 |
| 로딩 · 메모리 | 약 18초 · 약 2GB | 약 30~40초 · 약 2~3GB (k8s 파드 실측 약 1.7GB) |
| 예시·곡선 | 업종별 예시 70건, 과거 GPU 곡선 | 업종별 예시 **없음** → 검증 샘플 10건을 예시로, 곡선은 선택 검증 |
| 상태 | — | 통합 확인용 (정식 운영 승인·사람 품질 평가 전) |

- 확인: Linux(dev container)에서 샘플 10건 일치(±0.01), 실제 모델 통합 테스트 통과, 쿠버네티스 배포(무중단 교체 중 파드 2개도 7.6GB 안에서 동작)
- 실측: "이 옷 세탁기 돌려도 되나요?"(의류) 0.741로 적중(오전 모델은 미적중), "금요일 발송 가능한가요?"는 모델이 "오늘 정상 출고" 답장을 적중 → **요일 규칙이 계속 필요**

**10-12 오전 전달본으로 바뀐 것** — 아래 10-07 표보다 우선 (지금은 위 앙상블로 교체됨)

| 항목 | 10-07 답변 | 10-12 전달본 |
|---|---|---|
| 판정 | 가장 가까운 캐시 1개 + LightGBM(특징 11개) | **가까운 캐시 5개를 LightGBM이 재판정(특징 43개)**, 확률 ≥ 기준값 **그리고** 다른 의도 점수 차이 ≥ 0.10 |
| 기준값 | 0.8175606002894978 | **0.88** + `different_intent_margin` **0.10** (`thresholds.json`) |
| 캐시 | 658개 | **595개** (cluster_id 0~594, 답장 2개 576 / 1개 16 / 0개 3) |
| 판정 패키지 | 없음 | `semcache_core` **1.0.0** wheel, `load(folder, validate=True)` |
| 임베딩 | HF 캐시 | 전달 폴더 안 `encoder/` (BGE FP32 가중치 포함) |
| 버전 | torch 2.12.0+cpu 후보 | **torch 2.12.0+cpu**, transformers 5.18.0 확정 (글자까지 일치해야 로딩) |
| 샘플 검증 | 없음 | `validation/sample_10.csv`·`expected.json` (허용 오차 1e-6). Linux에서도 통과 확인 |
| 성능 (ML 발표) | validation 0.9500 / 0.2701 | 과거 GPU test 정밀도 95.57%·처리 25.43%, CPU 표본 200건 94.62%. CPU 판정 p50 125ms |
| 운영 승인 | — | **아직** (`production_approved=false`: 사람 독립 평가·CPU 전체 품질·대상 서버 검증 남음) |

**ML 답변으로 정해진 것 (회의 10-06 대비, 10-07 기준)**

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

**B3(실제 모델 연결) 전에 남은 것** — 10-12 전달본으로 대부분 해결
1. ~~`semcache_core` 패키지~~ → 1.0.0 wheel (10-12)
2. ~~캐시 컬럼 변환, 답장 틀 문제~~ → 전달본에서 처리 (10-12)
3. ~~CPU 질의·적중 일치, 시간·메모리 실측~~ → CPU/GPU 230건 판정 일치(cluster 229/230), p50 125ms, RSS 2.18GiB (10-12)
4. ~~전달 묶음~~ → `bundle/` (10-12)
5. ~~샘플 10건·`expected.json`~~ → 포함 (10-12)
6. MLflow 주소·인증·저장 위치, 품질 기준, 승격·rollback 절차 (P-07~09·11) → **아직 미정**

**ML 쪽에 전달·요청할 것** (10-12) — 10-12 결정: 피드백 문서는 따로 보내지 않고, 요일 문제는 서비스 규칙(`time_guard.py`)으로 마무리한다. 아래는 기록용
- 전달본 `verify_bundle.py` 버그: `main()` 안 변수 `concurrent`가 모듈 이름을 가려 동시 호출 검사 줄에서 항상 `UnboundLocalError` (샘플 검증은 그 전에 통과)
- 답장 품질: "금요일 발송 가능한가요?" → "주문하신 건은 금일 출고됩니다"가 적중 (샘플에서도 accepted). 서비스 쪽 임시 규칙(요일 불일치 막기, `time_guard.py`)으로 막아 둠 (10-12). 모델에서 고쳐지면 규칙 삭제
- 시연용 예시: 가구인테리어·병원·음식점·의류·패션은 예시 5건이 모두 미적중 → 업종별 적중 예시 요청
- 운영 승인 일정, `ML_답변_2026-10-12`의 수정 제안 8개·미정 4개(P-07~09 MLflow, P-08 재시작 시 활성 버전) 팀원 확인

**알려진 한계: 다른 업종 캐시 적중** (2026-10-13 확인 → 같은 날 "배송 없는 가게의 배송 답장 막기"로 해결, 아래 "메뉴 표" 줄. 모델이 다른 업종 캐시를 적중시키는 것 자체는 그대로라 배송 외의 엉뚱한 답장은 남을 수 있다)
- 모델은 문의 업종이 아닌 **다른 업종의 캐시도 적중**시킨다. 예: 음식점(A식당) "언제 오나요" → 식품 캐시 153번(배송_날짜_질문, 적중 확률 0.97) → "주문 건은 어제 저희 측에서 출고되어 배송 중…" 택배 답장이 자동으로 나감.
- 캐시가 적은 업종(음식점 18개, 병원 8개, 카페 7개, 건강 2개)에 짧고 일반적인 질문("언제 오나요", "얼마예요")이 오면 생기기 쉽다.
- 결정: 식품 쪽 답장이라 크게 문제 되지 않는다고 보고 두었다. 시연에서는 가게 상황이 드러나는 질문을 쓰고, 나오면 사장님 화면에서 자동 답장을 끄고 직접 답하는 장면으로 보여 준다.
- 나중에 막는다면: 가게 정보에 택배 배송(`shipping`)이 없는 업종(음식점·카페·병원·슈퍼)은 출고·배송·택배 말이 든 답장 틀을 빼고 LLM으로 (요일 검사처럼 서비스 규칙, 판정 이유 `no_shipping`). 같은 업종 캐시만 인정하는 방법은 캐시가 적은 업종의 LLM 호출이 크게 늘어 보류.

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

- **OpenAI 요금**: `.env`에 키가 있으면 캐시 미적중 메시지·다시 생성마다 실제 호출(1건 약 1~2원). 확인용으로는 `OPENAI_API_KEY=`를 앞에 붙여 목업으로 띄운다.
- **실제 모델 로딩**: 백엔드를 켜면 약 20초 동안 모델을 읽고 샘플 10건을 검증한다. 그동안 `/readyz`·메시지 API는 503 (버그 아님). 실패하면 `/readyz`의 `reason`에 이유가 나온다
- **메모리**: 실제 모델은 백엔드 프로세스에서 2~3GB를 쓴다. ML 파이프라인 작업실(GPU 작업자)까지 같이 켜면 Docker Desktop 메모리가 부족할 수 있다
- **테스트와 `.env`**: 테스트는 `.env`가 `MODEL_SOURCE=local`이어도 `none`으로 덮어써서 실제 모델을 읽지 않는다 (`tests/conftest.py`)
- **지금 어떤 LLM이 도는지 확인**: http://localhost:8000/api/model 의 `llm_provider` (`openai` / `mock`). `.env`가 없거나 키가 비면 `mock`이고, 화면의 비용도 가짜 값이다.
- **`.env`를 바꾼 뒤에는 백엔드를 다시 켠다**: `--reload`는 `.py` 파일 변경만 감지한다.
- **DB 구조 변경(다른 PC)**: 이미 DB를 만든 PC는 `backend/README.md`의 "DB 변경 기록" SQL을 실행한다 (2026-10-07 `customer_name`, 2026-10-12 `decisions.reason`, 2026-10-13 `conversations.auto_reply`, 2026-10-14 `customers` 표·`conversations.customer_id`). 빠뜨리면 서버가 시작할 때 "DB 구조가 코드와 다릅니다. 없는 칸: …"으로 멈춘다 (10-12 추가. 그 전에는 서버는 켜지고 고객 목록·메시지 API만 500이 나서 원인을 찾기 어려웠다)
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

## 7. 웹으로 공유하는 방법 (10-12)

**지금 방식: Cloudflare 임시 터널** (내 PC의 http://localhost를 https 임시 주소로 공개, 계정 필요 없음)
1. 처음 한 번: `winget install --id Cloudflare.cloudflared` (설치 후 터미널 창을 새로 연다)
2. 서비스를 켠다: 쿠버네티스(`k8s/README.md`) 또는 compose(`docker compose up -d --build`). http://localhost 가 열리면 된다
3. 아무 폴더의 cmd·PowerShell에서 `cloudflared tunnel --url http://localhost:80` → 나오는 `https://….trycloudflare.com` 주소를 공유
4. 끝낼 때 그 창에서 `Ctrl+C`. 다시 열면 주소가 바뀐다. 공유 중에는 PC·Docker·그 창이 켜져 있어야 한다

**공개 전 보호 장치** (10-12 모두 적용)
| 장치 | 내용 | 설정 |
|---|---|---|
| OpenAI 자동 충전 끄기 | 선불 잔액 이상은 절대 나가지 않는 최종 한도 | OpenAI 대시보드 (직접, 완료) |
| 하루 AI 비용 한도 | 오늘(한국 시간) LLM 비용이 한도를 넘으면 그날은 OpenAI를 부르지 않고 기본 안내 답장("문의 주셔서 감사합니다. 확인 후 안내드리겠습니다."). 캐시 답장은 그대로. 대시보드 "오늘 AI 비용" | `.env`·configmap `LLM_DAILY_BUDGET_KRW` (기본 2000, 0이면 한도 없음) |
| 접속 비밀번호 | nginx Basic Auth. 화면·`/api` 모두 아이디·비밀번호를 묻는다. 둘 다 있을 때만 켜짐 (개발 서버 5173에는 없음) | `.env`의 `SITE_USER`·`SITE_PASSWORD` → compose는 `docker compose up -d frontend`, 쿠버네티스는 `make-secret.ps1` 후 `rollout restart deployment/frontend` |
| 관리용 주소 비공개 | 터널은 화면(80)만 연다. `/admin`은 nginx가 넘기지 않는다 | — |

- 모든 접속자가 같은 DB를 본다 (사용자 구분 없음). 시연 전에 쿠버네티스 DB를 비우려면 `k8s/README.md`
- 고정 주소·상시 운영이 필요하면 클라우드 VM(메모리 4GB 이상, 모델 때문)에 compose로 올린다 (아직 안 함)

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
- [x] **최종 모델·교체 방식** (2026-10-13 → **2026-10-14 갱신**: 최종 모델은 `full-source-split-20261014-precision95-maxcoverage-v1`, 패키지 1.1.0. 아래는 10-13 당시 기록) `precision95-20261012-point-selected-contract1`을 **최종 모델**로 쓴다. 교체 방식은 `local`(전달 폴더 + `.env`의 `MODEL_VERSION`). 모델을 더 바꾸지 않으므로 ML 답변 **P-08**(reload 뒤 재시작 시 활성 버전)은 문제없음 — 재시작하면 늘 `.env`의 최종 모델로 켜진다
- [ ] **ML 답변 후속**: `ML_답변_2026-10-12`의 수정 제안 항목(대부분 반영함) 팀원 확인, 운영 승인 일정(`production_approved=false`, 지금 모델은 "통합 확인용") (5-2). 피드백 문서는 보내지 않기로 함 (10-12)
- [ ] **`mlflow` 방식** (나중에, 10-13 보류): 백엔드가 MLflow에서 모델을 직접 내려받는 방식. ML 답변 **P-07**(별칭 champion·candidate·previous와 시작 시 읽을 별칭)·**P-09**(MLflow 담당·주소·인증·저장 위치)를 그때 함께 정한다. 지금은 `local`로 충분
- [x] **`.env.example`의 `MODEL_SOURCE` 예시 값**: `mock`으로 변경 (B2-1, 10-08). 코드 기본값은 `none`
- [x] **실제 OpenAI 키 사용 시점**: 2026-10-12부터 이 PC에서 사용 중
- [x] **가짜 비용이 섞인 DB 기록**: 2026-10-12 DB 초기화로 지움 (절감률 계산 시작과 함께)
- [x] **OpenAI 요금 보호**: 자동 충전 끔(선불 잔액이 최종 한도) + 앱의 하루 AI 비용 한도 2,000원 (10-12)
- [x] **웹 공유**: Cloudflare 임시 터널 + 접속 비밀번호 (10-12, 7장)
- [x] **요일 불일치 규칙**: B안 (2026-10-12). 문의에 요일이 있을 때만 검사한다 — 상대 시점("어제 주문 → 오늘 출고")까지 검사하면 맞는 답장을 막기 때문 (ML 샘플 2번)
- [ ] **시뮬레이션 곡선** (10-14): 새 모델 전달본에 `threshold_curve.csv`가 없다. ML 팀에 요청, 받으면 모델 폴더 `validation/`에 넣고 백엔드를 다시 켜면 된다
- [ ] **옛 모델 폴더 정리** (발표 뒤): `ml-pipeline/data/10_delivery/precision95-20261012-point-selected-contract1/`(3.3GB). 드라이브 원본 확인 뒤 지운다
- [ ] **고정 주소** (보류, 10-13): Cloudflare 이름 있는 터널. 계정·도메인·토큰이 준비되면 진행. 임시 터널은 SSE를 지원하지 않아 화면이 3초 확인으로 바뀌므로, 완전한 실시간에는 이것이 필요
- [x] **고객 로그인·게스트·관리자 모드** (2026-10-14): 이메일 + 비밀번호, 게스트는 DB에 남고 고객 쪽 기록에만 안 보임, 관리자 모드는 `/`로 보내기만 (nginx 비밀번호). [`계획_고객로그인.md`](계획_고객로그인.md)
- [ ] (나중에, 확장) 회원가입·비밀번호 찾기·로그인 만료, 가게별 사장님 계정, 로그인 시도 횟수 제한
- [ ] (나중에) 시연용 고객 불러오기 버튼(고객 목록 B안), 고객 이름 바꾸기

---

## 9. 작업 기록 (커밋 순서, `BackEnd` → 10-08부터 `intergrated`)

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
| `6521123` · `6b19e9c` | 진행상황 저장, 미팅2 (ML 답변 요청·답변 문서) |
| `dbb0dba` B2 | 가짜 판정기, 시뮬레이션·예시 API, `{숫자}` 빈칸, 같은 답장 합치기 |
| `e79c391` UI 개선 · `2d044c1` f6 | 추천 카드·표시 형식 개선, F6 설정·시뮬레이션 화면 |
| `c1c2305` · `38dc827` · `15a5378` · `ca82ea7` · `79fca8b` · `f8fa1c7` | ML 파이프라인 코드(`ml-pipeline/`) 합치기 (`intergrated` 브랜치) |
| `3b29506` | `semcache_core` 오류 수정 (ML 쪽) |
| `15d352b` IT-A | 시뮬레이션 곡선 교체 (ML 파이프라인 결과) |
| `f22c4e2` IT-B | 모델 로딩 구조 (`/readyz`, `/admin/reload`, `/api/model`) |
| `0af05a5` IT-C | 실제 모델 첫 연결 (개발용 묶음, `semcache_core` 0.3.1) |
| `916757e` IT-D | ML 전달본 연결 (`semcache_core` 1.0.0), 곡선·예시를 모델에서 읽기 |

참고: 중간에 다른 프로젝트의 HAPT 데이터(80MB)가 실수로 커밋·푸시되어, 로컬 reset + 강제 푸시로 원격 기록에서 제거했다. 터미널 푸시가 "Repository not found"로 실패하면 Windows 자격 증명 관리자의 `git:https://github.com` 항목을 지우고 다시 로그인한다.
