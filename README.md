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

서비스(쿠버네티스 또는 compose)를 켠 뒤 아무 폴더의 터미널에서 `cloudflared tunnel --url http://localhost:80` → 나오는 `https://….trycloudflare.com` 주소를 공유한다. 공유 전에 `.env`의 `SITE_USER`·`SITE_PASSWORD`(접속 비밀번호)를 채우고 반영한다. 하루 AI 비용 한도는 `LLM_DAILY_BUDGET_KRW`(기본 2,000원). 자세한 내용은 `docs/PROGRESS.md` 7장.

## 쿠버네티스로 실행 (B4)

Docker Desktop 쿠버네티스에 같은 이미지를 올린다. 준비·적용·확인·모델 교체는 [`k8s/README.md`](k8s/README.md). 화면은 http://localhost, 관리용은 http://localhost:30801. compose의 frontend와 포트 80이 겹치므로 둘 중 하나만 켠다.

## 배포 형태로 실행 (F7, Windows 터미널, 저장소 루트)

DB·백엔드·화면을 모두 컨테이너로 띄운다. dev container 없이도 서비스가 돌아간다.

```bash
docker compose up -d --build
```

- 화면: **http://localhost** (nginx가 빌드한 화면 파일을 주고, `/api`만 백엔드로 넘긴다)
- 백엔드 관리용: http://localhost:8001/readyz, `/docs`, `/admin/reload` (이 PC에서만 열린다. 화면 주소로는 `/admin`을 부를 수 없다)
- 처음 빌드는 torch 등 약 1GB를 받아서 몇 분 걸린다. 백엔드는 켜진 뒤 약 30초 동안 모델을 읽는다 (`docker compose ps`에서 `healthy`가 되면 준비 완료)
- 필요한 것: 루트 `.env`, ML 전달본(`ml-pipeline/ML-model/…/wheels/`의 판정 패키지, 없으면 백엔드 이미지 빌드 실패), 모델 전달 폴더(`ml-pipeline/data/10_delivery/`, 컨테이너에 읽기 전용으로 연결)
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
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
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
| 다음 | 웹 공유 시 OpenAI 월 한도·접속 제한, (선택) mlflow 방식 | 진행 예정 |

단계별 안내는 `docs/prompts/README.md`를 본다.
