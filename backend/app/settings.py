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
    # 캐시 판정 2단계 (ML 팀원 모델 기준):
    # 1단계: 가장 가까운 캐시와의 유사도가 similarity_threshold 이상이면 후보
    # 2단계: LightGBM "같은 질문일 확률"(hit_prob)이 default_threshold 이상이면 적중
    # TODO(ML팀 연결): similarity_threshold는 Verifier(local/mlflow) 구현에서 사용
    default_threshold: float = 0.76
    similarity_threshold: float = 0.8


@lru_cache
def get_settings() -> Settings:
    return Settings()
