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

## 결정 사항 (2026-10-06 회의, 자세히: docs/meeting/2026-10-06_스택_아키텍처.md)
- 서비스 본체는 이 저장소의 React + FastAPI다. ML 팀원 코드(`server.py`의 판정 로직)는 Verifier로 연결하는 판정 엔진이다.
- 판정은 2단계: 유사도 ≥ `SIMILARITY_THRESHOLD`(0.8) → LightGBM 확률 ≥ `DEFAULT_THRESHOLD`(0.76)이면 캐시 적중.
- 업종 14개: 가구인테리어, 건강, 기타, 디지털가전, 병원, 뷰티, 생활잡화, 슈퍼, 식품, 음식점, 의류, 출산육아, 카페, 패션 (데이터 category 값과 글자까지 같게).
- 답장 빈칸은 개체명 9종: {가격} {수량} {크기} {장소} {조직} {사람} {시간} {날짜} {상품명}. 백엔드 정의는 `backend/app/prompts.py`의 `SLOT_NAMES` 한 곳.
- ML 팀원 학습 환경은 Python 3.10이다. B3에서 모델 파일을 3.13에서 읽을 수 있게 scikit-learn·LightGBM 버전을 학습 환경과 맞춘다.

## 핵심 설계 규칙
- 캐시 판정은 Verifier 인터페이스 뒤에 숨긴다. MODEL_SOURCE=none|mock|local|mlflow 로 구현을 고른다.
- LLM은 LLMClient 인터페이스 뒤에 숨긴다. 키가 없으면 MockLLM으로 자동 전환한다.
- API 키는 백엔드에만 둔다. 프론트엔드에서 OpenAI를 직접 부르지 않는다.
- 모든 LLM 호출의 토큰 수와 비용(원)을 DB에 기록한다.
- ML 팀과 연결되는 곳에는 `# TODO(ML팀 연결)` 주석을 단다.
- DB로 바꿔야 하는 곳에는 `# TODO(DB 단계)` 주석을 단다.

## 임시 구현 (DB·ML 완성 후 교체)
DB와 ML 모델이 아직 없어서 아래는 임시 구현이다. API 주소와 응답 형식은 확정본으로 만들고, 안쪽 구현만 나중에 바꾼다.
교체할 때 함수 이름·인자·반환 형식은 유지해서 프론트엔드와 API를 고치지 않게 한다.

| 항목 | 지금 (임시) | 교체 후 | 위치 |
|---|---|---|---|
| 저장소 | 서버 메모리 (재시작하면 사라짐) | PostgreSQL + SQLAlchemy (`app` 스키마) | `backend/app/store.py` |
| 캐시 판정 | `MODEL_SOURCE=none` (NoCacheVerifier, 항상 미적중) | ML 팀원 모델 (`local` / `mlflow`) | `backend/app/verifier.py` |
| 절감률·추정 절감액 | 계산하지 않음 (`/api/stats`에서 null) | 기능 완성 후 계산식 확정 | `/api/stats` |
| 처리 이력 로그 | 서버 메모리, 최근 5000개 (재시작하면 사라짐) | PostgreSQL `events` 테이블 | `backend/app/store.py` (`add_event`) |
| 모델 로딩 상태 | `/readyz`가 항상 200 | 모델 로딩(약 25초) 전에는 503 | `backend/app/main.py` |
| docker-compose | 없음 (uvicorn 직접 실행) | backend + postgres (+ mlflow) | 루트 |

- 임시 구현을 새로 추가하면 이 표에 한 줄 추가한다.
- 교체가 끝나면 이 표에서 해당 줄을 지운다.

## 작업 방식
- 코드를 쓰기 전에 파일 목록과 계획을 먼저 보여주고 확인을 받는다.
- 한 번에 한 단계만 진행하고, 끝나면 멈춘다.
- requirements.txt와 package.json의 버전은 고정한다.
- 비밀 값(.env)은 절대 커밋하지 않는다.

## 프론트엔드 작업 방식
- 나는 JS/HTML/CSS를 오랜만에 한다.
- 단계마다 알려준다: 1) 바꾼 파일과 이유 2) 이번에 쓴 핵심 개념 2~3개 3) 브라우저에서 직접 확인하는 방법
- 라이브러리는 꼭 필요할 때만 추가하고 이유를 말한다.
