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
docker-compose.yml 개발용 PostgreSQL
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
| 다음 | 효과 확인(사장님 선택 비율), 빌드·배포(F7·B4) | 진행 예정 |

단계별 안내는 `docs/prompts/README.md`를 본다.
