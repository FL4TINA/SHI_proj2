import os

# 테스트 DB: 기본은 SQLite 메모리 DB (Docker 없이 바로 실행).
# 실제 PostgreSQL로 확인하려면 TEST_DATABASE_URL을 준다 (README 참고). 테스트마다 테이블을 지우고 다시 만든다.
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "sqlite+pysqlite:///:memory:")
if not TEST_DATABASE_URL.startswith("sqlite") and not TEST_DATABASE_URL.rstrip("/").endswith("_test"):
    # 테스트는 테이블을 지우므로 개발용 DB(semcache)에 잘못 붙으면 데이터가 사라진다
    raise RuntimeError("TEST_DATABASE_URL의 DB 이름은 _test로 끝나야 합니다 (예: .../semcache_test)")

# app.main은 import될 때 서버용 앱(app = create_app())도 만든다. 그때 .env의 PostgreSQL에 붙지 않도록 먼저 바꿔 둔다.
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
# .env가 MODEL_SOURCE=local이어도 서버용 앱이 실제 모델(2GB)을 읽지 않게 한다. 실제 모델 테스트는 자기 앱을 따로 만든다
os.environ["MODEL_SOURCE"] = "none"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import make_engine, reset_db  # noqa: E402
from app.main import create_app  # noqa: E402
from app.settings import Settings  # noqa: E402


@pytest.fixture
def settings() -> Settings:
    if not TEST_DATABASE_URL.startswith("sqlite"):
        # PostgreSQL은 테스트끼리 DB를 같이 쓰므로 매번 비운다 (SQLite 메모리 DB는 앱마다 새로 생긴다)
        engine = make_engine(TEST_DATABASE_URL)
        reset_db(engine)
        engine.dispose()
    # .env를 읽지 않고 키를 비워서 항상 MockLLM을 쓴다 (실제 API 호출 방지)
    return Settings(
        _env_file=None,
        openai_api_key="",
        llm_price_in_usd_per_1m=2.5,
        llm_price_out_usd_per_1m=10.0,
        usd_krw=1400,
        database_url=TEST_DATABASE_URL,
        seed_demo_accounts=False,  # 시연 계정은 test_accounts.py에서만 (대화 개수를 세는 테스트가 있어서)
    )


@pytest.fixture
def client(settings) -> TestClient:
    return TestClient(create_app(settings))
