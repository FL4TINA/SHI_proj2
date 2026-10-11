from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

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

    model_source: str = "none"  # none | mock | local | mlflow
    # 캐시 판정: 가장 가까운 캐시를 찾고, LightGBM "같은 질문일 확률"(hit_prob)이 이 값 이상이면 적중.
    # ML 쪽 validation 선정값 (ML 답변 L-03). 반올림하면 경계 근처 판정이 달라지므로 그대로 쓴다.
    # 유사도 필터(옛 SIMILARITY_THRESHOLD 0.8)는 쓰지 않는다 (ML 답변 L-02).
    # TODO(ML팀 연결): 실제 모델(local/mlflow)에서는 전달 폴더의 thresholds.json 값을 기본값으로 쓴다
    default_threshold: float = 0.8175606002894978
    # 실제 모델(MODEL_SOURCE=local): MODEL_DIR/<MODEL_VERSION> 전달 폴더를 읽는다. reload의 version은 폴더 이름
    model_dir: str = ""
    model_version: str = ""
    # 임베딩 모델(bge-m3)이 있는 Hugging Face 캐시 폴더. 비우면 HF_HOME 환경 변수 / 기본 위치
    hf_home: str = ""
    # 공식 검증(샘플 10건)을 통과한 묶음만 받을지. 개발용 묶음은 검증이 없어 False (정식 묶음을 받으면 True)
    model_require_ready: bool = False
    # POST /admin/reload의 관리자 토큰 (Authorization: Bearer <값>). 비어 있으면 reload를 받지 않는다 (항상 401)
    model_admin_token: str = ""

    # PostgreSQL (루트 docker-compose.yml의 postgres 서비스).
    # 백엔드는 dev container 안에서 돌기 때문에 Windows에 열린 5432 포트를 host.docker.internal로 찾아간다.
    postgres_user: str = "semcache"
    postgres_password: str = "change-me"
    postgres_db: str = "semcache"
    postgres_host: str = "host.docker.internal"
    postgres_port: int = 5432
    # 값을 주면 위 POSTGRES_* 대신 이 주소를 그대로 쓴다 (테스트의 SQLite 등)
    database_url: str = ""

    @property
    def db_url(self) -> str | URL:
        if self.database_url:
            return self.database_url
        # URL.create는 비밀번호의 특수문자(@, / 등)를 알아서 처리해 준다
        return URL.create(
            "postgresql+psycopg",
            username=self.postgres_user,
            password=self.postgres_password,
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
