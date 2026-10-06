# 프로젝트: 소상공인 문의 답장 시맨틱 캐시 챗봇

## 배경
- 사장님용 답장 도우미 챗봇이다. 고객 메시지가 오면 답장 초안을 만들고, 사장님이 확인해서 고른다.
- LLM 비용을 줄이는 것이 목적이다. 반복 문의는 저장된 답장 틀(캐시)로 처리하고, 캐시가 맞지 않을 때만 LLM(OpenAI)을 호출한다.
- 캐시 적중 판정은 ML 팀원이 만든다(bge-m3 임베딩 → 최근접 군집 검색 → LightGBM).
- 나는 프론트엔드와 백엔드를 맡는다. ML 학습 코드, Kedro, Airflow는 만들지 않는다.

## 환경
- Windows + WSL2(Ubuntu), Docker Desktop(Kubernetes 활성화)
- Python 3.13, FastAPI, SQLAlchemy 2.x, PostgreSQL
- 프론트엔드: React + Vite + JavaScript(TypeScript 아님), Recharts
- LLM: OpenAI API, 모델명은 환경 변수 LLM_MODEL(기본 gpt-4o)

## 핵심 설계 규칙
- 캐시 판정은 Verifier 인터페이스 뒤에 숨긴다. MODEL_SOURCE=none|mock|local|mlflow 로 구현을 고른다.
- LLM은 LLMClient 인터페이스 뒤에 숨긴다. 키가 없으면 MockLLM으로 자동 전환한다.
- API 키는 백엔드에만 둔다. 프론트엔드에서 OpenAI를 직접 부르지 않는다.
- 모든 LLM 호출의 토큰 수와 비용(원)을 DB에 기록한다.
- ML 팀과 연결되는 곳에는 `# TODO(ML팀 연결)` 주석을 단다.

## 작업 방식
- 코드를 쓰기 전에 파일 목록과 계획을 먼저 보여주고 확인을 받는다.
- 한 번에 한 단계만 진행하고, 끝나면 멈춘다.
- requirements.txt와 package.json의 버전은 고정한다.
- 비밀 값(.env)은 절대 커밋하지 않는다.

## 프론트엔드 작업 방식
- 나는 JS/HTML/CSS를 오랜만에 한다.
- 단계마다 알려준다: 1) 바꾼 파일과 이유 2) 이번에 쓴 핵심 개념 2~3개 3) 브라우저에서 직접 확인하는 방법
- 라이브러리는 꼭 필요할 때만 추가하고 이유를 말한다.
