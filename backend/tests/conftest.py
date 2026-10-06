import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.settings import Settings


@pytest.fixture
def settings() -> Settings:
    # .env를 읽지 않고 키를 비워서 항상 MockLLM을 쓴다 (실제 API 호출 방지)
    return Settings(_env_file=None, openai_api_key="", llm_price_in_usd_per_1m=2.5, llm_price_out_usd_per_1m=10.0, usd_krw=1400)


@pytest.fixture
def client(settings) -> TestClient:
    return TestClient(create_app(settings))
