from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# 저장소 루트의 .env (docker-compose와 같은 파일을 쓴다)
ROOT_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT_ENV_FILE, env_file_encoding="utf-8", extra="ignore")

    openai_api_key: str = ""
    llm_provider: str = "openai"
    llm_model: str = "gpt-4o"
    llm_price_in_usd_per_1m: float = 2.50
    llm_price_out_usd_per_1m: float = 10.00
    usd_krw: float = 1400
    llm_timeout_seconds: float = 15

    model_source: str = "none"
    default_threshold: float = 0.62


@lru_cache
def get_settings() -> Settings:
    return Settings()
