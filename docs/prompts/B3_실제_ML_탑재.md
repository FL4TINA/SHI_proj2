ML 팀원의 모델을 연결해줘. (`< >` 부분은 ML 팀원과 정한 값으로 바꿔서 붙여넣을 것)

- LocalVerifier(MODEL_SOURCE=local): MODEL_DIR 경로의 모델 파일을 읽는다.
  파일 구성: <ML 팀원이 정한 파일 목록>
- 판정 로직은 직접 구현하지 말고 core/의 semcache_core.recommend()를 import해서 쓴다.
- bge-m3는 HF_HOME 경로에 캐시하고 서버 시작 시 1번만 로드한다. 로딩 전에는 /readyz가 503.
- MlflowVerifier(MODEL_SOURCE=mlflow): models:/<모델 이름>@champion을 받아 LocalVerifier와 같은 방식으로 로드한다.
- POST /admin/reload: 모델을 다시 읽는다.
- docker-compose에 mlflow 서비스를 추가한다(--serve-artifacts, 백엔드 저장소는 postgres의 별도 DB).
- 검증 테스트: tests/fixtures/sample_10.csv의 10건 결과를 <Streamlit 결과 파일>과 비교한다.
- 학습 환경과 라이브러리 버전(Python, scikit-learn, LightGBM, sentence-transformers)이 같은지 확인하는 스크립트도 만들어줘.
