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
    # LLM 답장 한 건의 최대 출력 토큰. 답장은 1~2문장(보통 60~100토큰)이라 넉넉하다.
    # "긴 글을 써 달라" 같은 요청으로 한 번에 큰 비용이 나가지 않게 막는다 (2026-10-15)
    llm_max_output_tokens: int = 300
    # 하루(한국 시간 0시 기준) LLM 비용 한도(원). 넘으면 그날은 OpenAI를 부르지 않고 기본 안내 답장을 준다. 0이면 한도 없음
    llm_daily_budget_krw: float = 2000

    model_source: str = "none"  # none | mock | local | mlflow
    # 모델이 없을 때(none/mock)의 기본 기준값 (옛 ML 답변 L-03 validation 선정값, 반올림하지 않는다).
    # 실제 모델(local)은 전달 폴더의 thresholds.json 값(지금 0.88)을 쓴다. 유사도 필터(옛 SIMILARITY_THRESHOLD)는 없다
    default_threshold: float = 0.8175606002894978
    # 실제 모델(MODEL_SOURCE=local): MODEL_DIR/<MODEL_VERSION> 전달 폴더를 읽는다. reload의 version은 폴더 이름.
    # 임베딩 모델(BGE)은 전달 폴더 안 encoder/에 들어 있다
    model_dir: str = ""
    model_version: str = ""
    # 로딩·교체 때 전달 폴더의 샘플 10건(validation/expected.json)을 돌려 보고, 다르면 거절한다
    model_require_ready: bool = True
    # POST /admin/reload의 관리자 토큰 (Authorization: Bearer <값>). 비어 있으면 reload를 받지 않는다 (항상 401)
    model_admin_token: str = ""
    # 고객 화면 대화 토큰을 만드는 비밀 키 (public.py). 비어 있으면 서버가 켜질 때마다 새로 만든다
    # (그러면 서버를 다시 켜면 고객 화면의 대화가 끊기고 새 대화로 시작한다)
    public_token_secret: str = ""
    # 서버가 켜질 때 시연 고객 계정(backend/data/demo_accounts.json)과 지난 대화를 넣는다 (이미 있는 이메일은 건너뜀)
    seed_demo_accounts: bool = True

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
