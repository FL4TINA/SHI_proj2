# SHI_proj2: 소상공인 문의 답장 시맨틱 캐시 챗봇

고객 문의가 오면 답장 초안을 만들어 사장님이 고르게 돕는 챗봇이다.
반복 문의는 저장된 답장 틀(캐시)로 처리하고, 캐시가 맞지 않을 때만 LLM(OpenAI)을 호출해 비용을 줄인다.
캐시 적중 판정 모델은 ML 팀원이 만들고, 이 저장소의 백엔드·프론트엔드가 그 모델을 연결해 쓴다.

> **처음이거나 다른 PC에서 이어서 작업한다면 [`docs/PROGRESS.md`](docs/PROGRESS.md)부터 읽는다.**
> 진행 현황, 시작 방법, 그리고 **나중에 반드시 교체해야 하는 임시 구현** 목록이 있다.

## 폴더 구조

```
.devcontainer/   개발 컨테이너 (Python 3.13 + Node.js 22)
backend/         FastAPI 백엔드 → backend/README.md
frontend/        React + Vite 프론트엔드
ml-pipeline/     ML 담당 코드 (Kedro·MLflow·웹 작업실) → ml-pipeline/README.md
docs/PROGRESS.md 진행 현황·인수인계 (임시 구현 목록 포함)
docs/ARCHITECTURE.md 프로그램 구조와 흐름
docs/prompts/    단계별 작업 안내 (B: 백엔드, F: 프론트엔드)
docker-compose.yml 개발용 PostgreSQL + 배포 형태 실행(백엔드·화면 컨테이너)
k8s/             쿠버네티스 매니페스트 (Docker Desktop) → k8s/README.md
CLAUDE.md        프로젝트 규칙
.env.example     환경 변수 틀 (복사해서 .env로 사용, .env는 커밋하지 않음)
```

## 개발 환경 시작

1. Docker Desktop을 켠다.
2. VS Code에서 이 폴더를 열고 `Ctrl+Shift+P` → **Dev Containers: Reopen in Container**
3. `.env.example`을 복사해 루트에 `.env`를 만들고 `OPENAI_API_KEY`를 채운다. 비워 두면 목업 답장으로 동작한다.
4. **Windows 터미널**에서 저장소 루트로 가서 PostgreSQL을 켠다 (아래 "DB 서버"). 한 번 켜 두면 Docker Desktop과 함께 자동으로 켜진다.

## DB 서버 (Windows 터미널, 저장소 루트)

PostgreSQL은 Docker 컨테이너로 돈다. `docker` 명령은 **dev container 안에는 없으므로** Windows 터미널(PowerShell)에서 저장소 루트(`docker-compose.yml`이 있는 폴더)로 가서 실행한다.
DB가 꺼져 있으면 백엔드가 "PostgreSQL에 연결할 수 없습니다"로 시작하지 않는다.

켜기

```bash
docker compose up -d postgres
```

상태 확인 (`STATUS`에 `healthy`가 보이면 준비 완료)

```bash
docker compose ps
```

끄기 (데이터는 남는다)

```bash
docker compose stop postgres
```

로그 보기 (켜지지 않을 때)

```bash
docker compose logs --tail 50 postgres
```

DB 안 직접 보기 (psql, 나갈 때는 `\q`)

```bash
docker compose exec postgres psql -U semcache -d semcache
```

- 접속 값(사용자·비밀번호·DB 이름)은 `.env`의 `POSTGRES_*`를 쓴다. `.env`가 없으면 `semcache` / `change-me` / `semcache`.
- 데이터는 Docker 볼륨(`pgdata`)에 저장된다. `docker compose down -v`는 **데이터까지 모두 지우므로** 주의한다.
- 테이블 구조 변경·초기화는 [`backend/README.md`](backend/README.md)의 "DB 변경 기록", "DB 초기화"를 본다.

## 웹으로 공유 (Cloudflare 임시 터널)

서비스(쿠버네티스 또는 compose)를 켠 뒤 아무 폴더의 터미널에서 `cloudflared tunnel --url http://localhost:80` → 나오는 `https://….trycloudflare.com` 주소를 공유한다. 공유 전에 `.env`의 `SITE_USER`·`SITE_PASSWORD`(접속 비밀번호)를 채우고 반영한다.

| 공유할 주소 | 누가 | 비밀번호 |
|---|---|---|
| `https://….trycloudflare.com/chat` | 고객 (로그인 또는 게스트 → 가게를 고르고 문의, AI 자동 답장·사장님 답장을 실시간으로 받음) | 없음 |
| `https://….trycloudflare.com/chat?guest` | 시연 참여자 (로그인 화면 없이 바로 게스트) | 없음 |
| `https://….trycloudflare.com/` | 사장님 (고객 목록, 자동 답장 켜기·끄기, 직접 답장, 대시보드) | `SITE_USER`·`SITE_PASSWORD` |

개발 중에는 http://localhost:5173/chat (고객) 과 http://localhost:5173 (사장님)을 창 두 개로 띄워 본다.

고객 화면 시연 계정 (지난 문의 기록 포함, 회원가입 없음): `demo1@tocr.kr` / `demo1234` (김민지), `demo2@tocr.kr` / `demo1234` (이준호). 로그인 화면에는 안내하지 않으므로 발표자가 직접 입력한다. 계정은 `backend/data/demo_accounts.json`.

임시 터널(trycloudflare)은 실시간 연결(SSE)을 지원하지 않는다. 그래서 터널로 들어온 화면은 자동으로 **3초마다 확인하는 방식**으로 바뀐다 (새 메시지가 최대 몇 초 늦게 보인다). 바로바로 보이게 하려면 이름 있는 터널(고정 주소)을 쓴다. 하루 AI 비용 한도는 `LLM_DAILY_BUDGET_KRW`(기본 2,000원). 자세한 내용은 `docs/PROGRESS.md` 7장.

## Git에 없는 파일 (다른 PC에서 실행할 때 따로 준비)

모델과 비밀 값은 Git에 올리지 않는다. 아래 파일을 **같은 경로**에 두어야 실제 모델로 실행된다 (팀 드라이브로 전달, 공개 저장소에 올리지 않는다).

| 무엇 | 경로 (저장소 기준) | 크기 | 없으면 |
|---|---|---|---|
| **모델 폴더** | `ml-pipeline/data/10_delivery/full-source-split-20261014-precision95-maxcoverage-v1/` (2026-10-14) | 3.3GB | 실제 모델을 못 읽는다 (`/readyz` 503). `.env`의 `MODEL_SOURCE=mock`이면 가짜 판정기로 실행 |
| **판정 패키지 wheel** | `ml-pipeline/ML-model/semantic_cache_handoff_full_20261014/runtime/semcache_core-1.1.0+full20261014-py3-none-any.whl` | 15KB | 백엔드 Docker 이미지 빌드 실패, dev container에 ML 라이브러리가 설치되지 않음 |
| **`.env`** | 저장소 루트 | 작음 | `.env.example`을 복사해서 값을 채운다 (아래 표) |
| DB 백업 (선택) | `backup/db_20261019/` (**Git에 있음**, 비공개 저장소라 커밋. 공개로 바꾸기 전에 지운다) | 수백 KB | 그냥 실행하면 새 DB로 시작한다. 예전 대화·판정·비용 기록을 되살리는 법은 [`docs/DB_백업_복원.md`](docs/DB_백업_복원.md) |

- 모델 폴더는 ML 전달본(`ml-pipeline/ML-model/semantic_cache_handoff_full_20261014/`)의 `runtime/model/` **내용**을 복사한 것이다 (임베딩 `encoders/` 포함). 이미 준비된 PC의 폴더를 **통째로** 복사해도 된다.
- 전달본 폴더 하나를 옮기면 wheel(`runtime/`)과 모델(`runtime/model/`)이 함께 간다. 설치 확인: 전달본 폴더에서 `python runtime/check.py --model-dir <모델 폴더>` → `PASS`.
- 이 전달본에는 화면용 곡선(`validation/threshold_curve.csv`)이 없어서 시뮬레이션 화면은 "임시 데이터"로 나온다.
- dev container를 만들기 **전에** wheel을 넣어 두면 ML 라이브러리(torch 등 약 1GB)가 자동으로 설치된다 (`.devcontainer/post-create.sh`).

`.env`에 채울 값 (`.env.example`에 예시와 설명이 있다):

| 이름 | 뜻 | 비밀 |
|---|---|---|
| `OPENAI_API_KEY` | OpenAI 키. 비우면 목업 답장(MockLLM) | ✅ |
| `POSTGRES_PASSWORD` | DB 비밀번호 (`POSTGRES_USER`·`POSTGRES_DB`·`POSTGRES_HOST`·`POSTGRES_PORT`도 함께) | ✅ |
| `MODEL_ADMIN_TOKEN` | 모델 교체(`/admin/reload`) 관리자 토큰. 비우면 교체 불가 | ✅ |
| `SITE_USER`, `SITE_PASSWORD` | 사장님 화면 접속 비밀번호 (배포 형태·쿠버네티스의 nginx). 고객 화면 `/chat`에는 걸리지 않는다. 비우면 비밀번호 없이 열림. 웹으로 공유할 때는 꼭 채운다 | ✅ |
| `PUBLIC_TOKEN_SECRET` | 고객 화면 대화 토큰을 만드는 비밀 키 (아무 긴 글자). 비우면 서버를 다시 켤 때마다 고객 화면 대화가 새로 시작된다 | ✅ |
| `MODEL_SOURCE` | `local`(실제 모델) / `mock`(가짜 판정기) / `none` | |
| `MODEL_DIR`, `MODEL_VERSION` | 모델 폴더 위치와 이름 (dev container 기준 `/workspace/ml-pipeline/data/10_delivery`, `full-source-split-20261014-precision95-maxcoverage-v1`) | |
| `MODEL_REQUIRE_READY` | 로딩 때 샘플 10건 검증 (`true` 권장) | |
| `LLM_MODEL`, `LLM_PRICE_*`, `USD_KRW` | LLM 모델·단가·환율 | |
| `LLM_DAILY_BUDGET_KRW` | 하루 AI 비용 한도(원). 넘으면 기본 안내 답장. 0이면 한도 없음 | |
| `DEFAULT_THRESHOLD` | 모델이 없을 때(none/mock)만 쓰는 기준값 | |

- `.env`는 Git에 올리지 않고, 메신저·드라이브로 보내지 않는다. PC마다 직접 만든다.
- 쿠버네티스는 `.env`에서 **비밀 값 6개**(`OPENAI_API_KEY`, `POSTGRES_PASSWORD`, `MODEL_ADMIN_TOKEN`, `SITE_USER`, `SITE_PASSWORD`, `PUBLIC_TOKEN_SECRET`)만 Secret으로 읽고, 나머지 설정은 `k8s/configmap.yaml`을 쓴다.

## 쿠버네티스로 실행 (B4)

Docker Desktop 쿠버네티스에 같은 이미지를 올린다. 화면은 **http://localhost**, 관리용은 http://localhost:30801. 모든 명령은 **Windows PowerShell, 저장소 루트**에서 실행한다. 자세한 설명·문제 해결은 [`k8s/README.md`](k8s/README.md).

준비: Docker Desktop → Settings → Kubernetes → Enable Kubernetes (클러스터 종류 **Kubeadm**), 위 "Git에 없는 파일" 세 가지. 저장소가 `C:\Users\samsung\SHI_proj2\SHI_proj2`가 아니면 `k8s/backend.yaml`의 모델 폴더 경로(`hostPath`)를 고친다.

**처음 배포할 때 (또는 모두 지운 뒤)**

```bash
docker compose build backend frontend
```
```bash
kubectl apply -f k8s/namespace.yaml -f k8s/configmap.yaml
```
```bash
powershell -ExecutionPolicy Bypass -File k8s\make-secret.ps1
```
```bash
kubectl apply -f k8s/postgres.yaml -f k8s/backend.yaml -f k8s/frontend.yaml
```

**켜기 (배포해 둔 상태에서 껐던 경우)**

```bash
kubectl -n semcache scale deployment/backend deployment/frontend statefulset/postgres --replicas=1
```

**상태 확인** (세 파드가 `1/1 Running`이면 준비 완료. 백엔드는 모델 로딩으로 약 40초)

```bash
kubectl -n semcache get pods
```

**끄기** (DB 기록은 남는다)

```bash
kubectl -n semcache scale deployment/backend deployment/frontend statefulset/postgres --replicas=0
```

**코드를 바꾼 뒤 반영**

```bash
docker compose build backend frontend
```
```bash
kubectl -n semcache rollout restart deployment/backend deployment/frontend
```

**`.env`의 비밀 값을 바꾼 뒤 반영**

```bash
powershell -ExecutionPolicy Bypass -File k8s\make-secret.ps1
```
```bash
kubectl -n semcache rollout restart deployment/backend deployment/frontend
```

**외부 공유 (Cloudflare 임시 터널, 아무 폴더에서)**

```bash
cloudflared tunnel --url http://localhost:80
```

- compose의 frontend와 포트 80이 겹친다. 쿠버네티스를 쓸 때는 `docker compose stop backend frontend`로 꺼 둔다.
- 쿠버네티스 안의 DB는 compose DB와 **따로**다 (기록이 공유되지 않는다).

## 배포 형태로 실행 (F7, Windows 터미널, 저장소 루트)

DB·백엔드·화면을 모두 컨테이너로 띄운다. dev container 없이도 서비스가 돌아간다.

```bash
docker compose up -d --build
```

- 화면: **http://localhost** (nginx가 빌드한 화면 파일을 주고, `/api`만 백엔드로 넘긴다)
- 백엔드 관리용: http://localhost:8001/readyz, `/docs`, `/admin/reload` (이 PC에서만 열린다. 화면 주소로는 `/admin`을 부를 수 없다)
- 처음 빌드는 torch 등 약 1GB를 받아서 몇 분 걸린다. 백엔드는 켜진 뒤 약 40초 동안 모델을 읽는다 (`docker compose ps`에서 `healthy`가 되면 준비 완료)
- 필요한 것: 위 "Git에 없는 파일" 세 가지 (`.env`, 판정 패키지 wheel, 모델 폴더 — 모델 폴더는 컨테이너에 읽기 전용으로 연결)
- 개발할 때와 **같은 DB**를 쓴다. 개발 방식으로 돌아가려면 `docker compose stop backend frontend`
- 메모리: 백엔드 컨테이너가 모델로 2~3GB를 쓴다. dev container의 백엔드까지 같이 켜면 모델이 두 번 올라간다

### 개발 모드(`npm run dev`)와 빌드 결과의 차이

| | 개발 모드 (dev container) | 빌드 결과 (배포 형태) |
|---|---|---|
| 화면 파일 | Vite가 요청마다 소스를 바로 변환해서 준다 | `npm run build`가 미리 하나로 묶고 줄인 파일(`dist/`)을 nginx가 그대로 준다 |
| 코드 수정 | 저장하면 화면이 바로 바뀐다 | 다시 빌드해야 바뀐다 (`docker compose up -d --build frontend`) |
| `/api` 넘기기 | `vite.config.js`의 프록시 → localhost:8000 | `frontend/nginx.conf` → backend:8000 (compose 서비스 이름) |
| 크기·속도 | 파일이 많고 크다 (개발 도구 포함) | 압축(gzip)·캐시. 첫 화면 약 76KB(gzip), 그래프가 있는 시뮬레이션 화면은 그 탭을 열 때만 받는다 |
| 오류 표시 | 화면에 자세한 오류 | 자세한 오류 없음 (React 개발 경고도 빠진다) |
| 백엔드 | uvicorn `--reload` (코드 저장 시 재시작) | 이미지 안의 코드. 바꾸면 `docker compose up -d --build backend` |

## 실행 (컨테이너 터미널)

백엔드: http://localhost:8000/docs

```bash
cd /workspace/backend
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000 --timeout-graceful-shutdown 3
```

프론트엔드: http://localhost:5173

```bash
cd /workspace/frontend
npm run dev
```

## 진행 상황

| 단계 | 내용 | 상태 |
| --- | --- | --- |
| B1 | 캐시 없는 챗봇 (LLM 답장, 피드백·다시 생성·통계 API), PostgreSQL 저장소 | 완료 |
| F0~F3 | 프론트엔드 프로젝트, 채팅 화면, 백엔드 연결 | 완료 |
| F4~F5 | 추천 카드 버튼, 탭·대시보드·처리 이력 로그, 왼쪽 고객 목록(메신저식) | 완료 |
| B2 | 가짜 판정기(`MODEL_SOURCE=mock`), 시뮬레이션·예시 API | 완료 |
| F6 | 설정·시뮬레이션 화면, 업종별 예시 버튼 | 완료 |
| ML 연결 | 모델 로딩·교체(`/readyz`, `/admin/reload`), 실제 모델 `MODEL_SOURCE=local` (ML 전달본 2026-10-12) | 완료 (ML 쪽 운영 승인 전) |
| 절감률 | 대시보드 절감률·추정 절감액 (LLM 평균 비용 기준) | 완료 |
| 서비스 규칙·표시 | 요일 불일치 막기, 업종별 답장 가이드·가게 정보, 판정 이유 표시 | 완료 |
| F7·B4 | 빌드·nginx·백엔드 컨테이너(docker compose), 쿠버네티스(k8s/) | 완료 |
| 공유·모바일 | Cloudflare 임시 터널, 접속 비밀번호, 하루 AI 비용 한도, 모바일 화면 전환 | 완료 |
| 다음 | LLM 토큰 비용 줄이기, 고정 주소(이름 있는 터널), (선택) mlflow 방식 | 진행 예정 |

단계별 안내는 `docs/prompts/README.md`를 본다.
