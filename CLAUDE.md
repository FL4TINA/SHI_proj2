# 프로젝트: 소상공인 문의 답장 시맨틱 캐시 챗봇

## 배경
- 소상공인 고객 문의 **자동 답장** 챗봇이다 (2026-10-13 전환). 고객은 고객 화면(`/chat`)에서 가게를 고르고 문의하고, 서버가 바로 답한다(AI 자동 답장). 사장님은 관리 화면(`/`)에서 모든 대화를 실시간으로 보고, 고객별로 자동 답장을 끄고 직접 답하거나 답장 추천을 골라 보낼 수 있다. 고객 ↔ 서버 ↔ 사장님.
  - 전환 전(2026-10-13 이전)에는 사장님이 고객 메시지를 직접 입력하고 답장 초안을 골라 보내는 도우미였다. 그 방식은 "자동 답장 꺼짐"으로 남아 있다. 되돌리기: `docs/자동답장_되돌리기.md`
- LLM 비용을 줄이는 것이 목적이다. 반복 문의는 저장된 답장 틀(캐시)로 처리하고, 캐시가 맞지 않을 때만 LLM(OpenAI)을 호출한다.
- 캐시 적중 판정은 ML 팀원이 만든다(bge-m3 임베딩 → 최근접 군집 검색 → LightGBM).
- 나는 프론트엔드와 백엔드를 맡는다. ML 학습 코드와 Kedro 파이프라인은 만들지 않는다 (Kedro는 ML 쪽이 학습·모델 묶음 만들기에 쓴다).
- Airflow는 쓰지 않는다 (2026-10-08 확인). 재학습·모델 교체는 사람이 시작하고, 파이프라인 담당이 스크립트나 curl로 `POST /admin/reload`를 부른다.

## 환경
- Windows + WSL2(Ubuntu), Docker Desktop(Kubernetes 활성화)
- Python 3.13, FastAPI, SQLAlchemy 2.x, PostgreSQL
- 프론트엔드: React + Vite + JavaScript(TypeScript 아님), Recharts
- LLM: OpenAI API, 모델명은 환경 변수 LLM_MODEL(기본 gpt-4o)

## 결정 사항
2026-10-06 회의(docs/meeting/2026-10-06_스택_아키텍처.md)에서 정하고, 2026-10-07 ML 답변(docs/meeting/ML_답변_2026-10-07.md)으로 고쳤다.
ML 답변은 ML 쪽 AI가 정리한 답변안이라, "제안 수용"·"수정 제안" 항목은 ML 팀원의 사람 확인이 남아 있다 (docs/PROGRESS.md 5-2).
2026-10-12 ML 전달본으로 판정 규칙이 다시 바뀌었다. 오전 `reply_helper_ml_20261012`(BGE + LightGBM)에 이어 **오후 `precision95_delivery_20261012`(앙상블)로 교체** (`ml-pipeline/ML-model/`, Git 제외, 아래 반영).
- 서비스 본체는 이 저장소의 React + FastAPI다. ML 팀원의 판정 로직은 Verifier로 연결하는 판정 엔진이다. ML 쪽이 판정 패키지 `semcache_core`(`load()` / `Engine.recommend()`)를 버전 고정 wheel로 제공하고, 백엔드는 특징 계산을 따로 만들지 않는다.
- 판정은 정책 1개(`all`): BGE·E5 임베딩 2개로 가까운 캐시(캐시 **647개**)를 찾고 → **앙상블**(LightGBM 25% + 문자 TF-IDF/SGD 75%) 점수 ≥ 기준값이면 캐시 적중. 유사도 필터(옛 0.8)는 쓰지 않는다. 판정 패키지는 `semcache_core` **1.0.0+ensemble1** (`load(model_dir, device)` / `recommend(text, category, threshold)`). 예전 1.0.0과 이름이 같아 한 환경에 하나만 설치된다.
- 기준값은 전달 폴더의 `thresholds.json`이 유일한 원천이다: 지금 **0.723** (선택 검증 정밀도 95.02%, 처리 비율 33.23%). 요청마다 보낸 `threshold`는 그 요청에만 적용한다. `.env`의 `DEFAULT_THRESHOLD`(0.8175606002894978)는 모델이 없을 때(none/mock)만 쓴다. `SIMILARITY_THRESHOLD`는 없앴다.
- 업종 14개: 가구인테리어, 건강, 기타, 디지털가전, 병원, 뷰티, 생활잡화, 슈퍼, 식품, 음식점, 의류, 출산육아, 카페, 패션 (데이터 category 값과 글자까지 같게).
- 답장 빈칸은 개체명 9종 {가격} {수량} {크기} {장소} {조직} {사람} {시간} {날짜} {상품명}에 **{숫자}를 더한 10종**이다 (실제 캐시에 {숫자}가 391번 나와서 추가, 2026-10-08 반영). 백엔드 정의는 `backend/app/prompts.py`의 `SLOT_NAMES` 한 곳, 프론트엔드는 `frontend/src/slots.js`.
- 캐시 답장 틀은 보통 2개지만 1개뿐이거나 두 개가 같은 캐시가 있다. 서비스 서버가 같은 답장을 하나로 합치고, 화면은 1개여도 정상 동작해야 한다.
- 업종별 답장 가이드·가게 정보는 `backend/data/category_profiles.json` 한 곳 (2026-10-12). LLM 지시문에 해당 업종 항목만 넣고, 가게 정보에 없는 사실은 지금처럼 빈칸으로 남긴다. 가게 정보는 **시연용 가상 값**(가게 이름 A식당·B가구 … N상점, 2026-10-13)이고, 설정 화면 편집은 아직 없다 (파일을 직접 고친다). 캐시 답장의 `{조직}` 빈칸은 답장 틀이 배송 이야기일 때만 택배사로 채운다 (`{조직}`이 브랜드로도 쓰이기 때문).
- 자동 답장 (2026-10-13): 대화마다 켜기·끄기(`conversations.auto_reply`, 기본 켜짐, 사장님 화면의 "자동 답장" 스위치). 켜져 있으면 첫 번째 답장(캐시·LLM)을 **빈칸을 모두 채워** 바로 보낸다 (`profiles.fill_all_slots`, 값은 JSON의 `auto_fill`·`_auto_fill`, 시연용 값). 사장님은 언제든 직접 메시지를 보낼 수 있다. 사장님 추천 카드(꺼져 있을 때)는 지금처럼 빈칸을 남긴다. 메시지 보낸 사람: customer / bot(자동 답장) / owner(사장님). 고객 화면에는 bot·owner 모두 가게 이름으로 보인다.
- ML 학습·서비스 환경은 Python 3.13이다. 판정 모델은 전달 폴더(`ensemble.joblib` + 지문)로 받는다. 라이브러리 버전은 전달본 `meta.json`과 같아야 한다 (다르면 로딩 거절). `backend/requirements-ml.txt`에 고정: torch **2.14.1+cpu**, transformers 5.19.0, sentence-transformers 6.1.0, scikit-learn 1.7.2, joblib 1.6.0, lightgbm 4.7.0 등 (2026-10-12 앙상블 전달본 기준).

## 핵심 설계 규칙
- 캐시 판정은 Verifier 인터페이스 뒤에 숨긴다. MODEL_SOURCE=none|mock|local|mlflow 로 구현을 고른다.
- LLM은 LLMClient 인터페이스 뒤에 숨긴다. 키가 없으면 MockLLM으로 자동 전환한다.
- API 키는 백엔드에만 둔다. 프론트엔드에서 OpenAI를 직접 부르지 않는다.
- 고객 API는 `/api/public/`으로 사장님 API(`/api/`)와 나눈다 (`backend/app/public.py`). 고객 응답에는 판정 정보·비용을 넣지 않는다. 고객 대화는 토큰(HMAC(`PUBLIC_TOKEN_SECRET`, 대화 번호))으로 보호하고, nginx는 `/chat`·`/api/public/`·`/assets/`만 비밀번호 없이 연다 (`frontend/nginx.conf`).
- 실시간은 SSE다 (`backend/app/events.py`, 저장소가 커밋 뒤 발행). 화면은 같은 메시지를 실시간·API 응답 양쪽으로 받을 수 있으므로 메시지 id로 합친다. uvicorn은 `--timeout-graceful-shutdown`을 붙여 켠다 (열린 실시간 연결 때문에 꺼지지 않는 문제).
- 모든 LLM 호출의 토큰 수와 비용(원)을 DB에 기록한다.
- ML 팀과 연결되는 곳에는 `# TODO(ML팀 연결)` 주석을 단다.
- DB로 바꿔야 하는 곳에는 `# TODO(DB 단계)` 주석을 단다.

## 임시 구현 (ML 완성·배포 단계에서 교체)
ML 모델이 아직 없고 배포 구성 전이라 아래는 임시 구현이다. API 주소와 응답 형식은 확정본으로 만들고, 안쪽 구현만 나중에 바꾼다.
교체할 때 함수 이름·인자·반환 형식은 유지해서 프론트엔드와 API를 고치지 않게 한다.

| 항목 | 지금 (임시) | 교체 후 | 위치 |
|---|---|---|---|
| 캐시 판정 | `local` = ML 앙상블 전달본 `precision95-20261012-point-selected-contract1` (2026-10-12, 샘플 10건 검증 통과, Linux 포함). 단 ML 쪽 **통합 확인용**(정식 운영 승인·사람 품질 평가 전, 보조 검증 정밀도 94.85%). 업종별 예시가 없어 예시 버튼은 검증 샘플 10건. `mlflow`는 아직 없음 | 운영 승인된 묶음으로 교체, `mlflow` 방식 추가. mock은 개발·테스트용으로 남긴다 | `backend/app/verifier.py` |
| 실시간 이벤트 전달 (SSE) | 서버 프로세스 메모리 안에서 전달 (`EventHub`). backend가 **1개**일 때만 정확하다 (2026-10-13, 고객 화면·사장님 화면 실시간) | backend를 여러 개로 늘리면 PostgreSQL `LISTEN/NOTIFY` 같은 공용 통로로 교체 | `backend/app/events.py` |
| 실시간 막힘 대비 (주기적 확인) | Cloudflare 임시 터널은 SSE를 지원하지 않아서, 화면이 `ping`을 못 받으면 3초마다 직접 확인한다 (2026-10-13) | 이름 있는 터널(고정 주소)로 바꾸면 그대로 둬도 되지만 확인은 불리지 않는다 | `frontend/src/streamWatch.js` |
| 요일 불일치 막기 | 문의에 요일(월~일요일)이 있는데 답장 틀의 시점 단어(금일·오늘·내일 등)와 겹치지 않으면 그 답장 틀을 빼고, 모두 빠지면 LLM (2026-10-12, "금요일" 문의에 "금일 출고" 답장이 적중하던 문제) | 모델이 시점 차이를 구분하면 규칙 삭제 (ML 쪽에 전달함) | `backend/app/time_guard.py`, `pipeline.py` |

- 임시 구현을 새로 추가하면 이 표에 한 줄 추가한다.
- 시뮬레이션 곡선·예시 문의는 **지금 쓰는 모델의 전달 폴더**(`validation/threshold_curve.csv`, `category_examples.csv`)에서 읽는다 (2026-10-12). 모델을 바꾸면 기준값·곡선·예시가 함께 바뀐다. 모델이 없거나(none/mock) 파일이 없으면 `backend/data/mock_*.csv`(화면에 "임시 데이터").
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
