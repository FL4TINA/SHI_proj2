# SHI_proj2: 소상공인 문의 답장 시맨틱 캐시 챗봇

고객 문의가 오면 답장 초안을 만들어 사장님이 고르게 돕는 챗봇이다.
반복 문의는 저장된 답장 틀(캐시)로 처리하고, 캐시가 맞지 않을 때만 LLM(OpenAI)을 호출해 비용을 줄인다.
캐시 적중 판정 모델은 ML 팀원이 만들고, 이 저장소의 백엔드·프론트엔드가 그 모델을 연결해 쓴다.

## 폴더 구조

```
.devcontainer/   개발 컨테이너 (Python 3.13 + Node.js 22)
backend/         FastAPI 백엔드 → backend/README.md
frontend/        React + Vite 프론트엔드
docs/prompts/    단계별 작업 안내 (B: 백엔드, F: 프론트엔드)
CLAUDE.md        프로젝트 규칙
.env.example     환경 변수 틀 (복사해서 .env로 사용, .env는 커밋하지 않음)
```

## 개발 환경 시작

1. Docker Desktop을 켠다.
2. VS Code에서 이 폴더를 열고 `Ctrl+Shift+P` → **Dev Containers: Reopen in Container**
3. `.env.example`을 복사해 루트에 `.env`를 만들고 `OPENAI_API_KEY`를 채운다. 비워 두면 목업 답장으로 동작한다.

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
| B1 | 캐시 없는 챗봇 (LLM 답장) | 완료 (DB·통계는 이후 추가) |
| F0~ | 프론트엔드 | 진행 예정 |

단계별 안내는 `docs/prompts/README.md`를 본다.
