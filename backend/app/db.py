"""PostgreSQL 테이블 정의와 연결. 모든 테이블은 app 스키마에 둔다.

테이블 구조를 바꾸면 개발 중에는 테이블을 지우고 다시 만든다 (create_all은 이미 있는 테이블을 고치지 않는다).
"""

from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    URL,
    Boolean,
    DateTime,
    Engine,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    create_engine,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.pool import StaticPool

SCHEMA = "app"

# PostgreSQL에서는 JSONB(검색·색인이 되는 JSON), SQLite(테스트)에서는 일반 JSON
JsonType = JSON().with_variant(JSONB(), "postgresql")


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class ConversationRow(Base):
    __tablename__ = "conversations"
    __table_args__ = {"schema": SCHEMA}

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_name: Mapped[str] = mapped_column(String(50))  # 고객 목록에 보이는 이름 (주지 않으면 "고객 {id}")
    category: Mapped[str | None] = mapped_column(String(50))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class MessageRow(Base):
    __tablename__ = "messages"
    __table_args__ = {"schema": SCHEMA}

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey(f"{SCHEMA}.conversations.id"), index=True)
    role: Mapped[str] = mapped_column(String(20))  # customer | owner
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class DecisionRow(Base):
    """메시지 한 건에 대한 판정과 답장 추천. "다른 답장(AI)"도 같은 메시지에 대한 새 판정으로 한 줄 추가된다."""

    __tablename__ = "decisions"
    __table_args__ = {"schema": SCHEMA}

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey(f"{SCHEMA}.conversations.id"), index=True)
    message_id: Mapped[int] = mapped_column(ForeignKey(f"{SCHEMA}.messages.id"))
    category: Mapped[str] = mapped_column(String(50))
    history: Mapped[list] = mapped_column(JsonType)  # 판정 당시의 최근 대화 (다시 생성할 때 같은 맥락을 쓰기 위해)

    # 캐시 판정
    verifier: Mapped[str] = mapped_column(String(20))
    model_version: Mapped[str | None] = mapped_column(String(100))
    threshold: Mapped[float] = mapped_column(Float)
    skipped_by_filter: Mapped[bool] = mapped_column(Boolean)
    hit: Mapped[bool] = mapped_column(Boolean)
    similarity: Mapped[float | None] = mapped_column(Float)
    hit_prob: Mapped[float | None] = mapped_column(Float)
    reason: Mapped[str | None] = mapped_column(String(30))  # 판정 이유 (pipeline.REASONS). 2026-10-12 추가, 이전 기록은 NULL
    # TODO(ML팀 연결): 군집 정보 형식({id, intent, rep_question})은 ML 팀과 합의 중이라 칸을 나누지 않고 JSON으로 둔다
    cluster: Mapped[dict | None] = mapped_column(JsonType)
    reference_templates: Mapped[list] = mapped_column(JsonType)  # 가까운 군집의 답장 틀 (LLM 참고용)

    # 답장 추천
    source: Mapped[str] = mapped_column(String(10))  # cache | llm
    suggestions: Mapped[list] = mapped_column(JsonType)  # [{text, slots}]

    # LLM 호출 (캐시 적중이면 0)
    llm_model: Mapped[str | None] = mapped_column(String(100))
    input_tokens: Mapped[int] = mapped_column(Integer)
    output_tokens: Mapped[int] = mapped_column(Integer)
    cost_krw: Mapped[float] = mapped_column(Float)
    latency_ms: Mapped[int] = mapped_column(Integer)

    regenerated_from: Mapped[int | None] = mapped_column(ForeignKey(f"{SCHEMA}.decisions.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    message: Mapped[MessageRow] = relationship(lazy="joined")


class FeedbackRow(Base):
    __tablename__ = "feedback"
    __table_args__ = {"schema": SCHEMA}

    id: Mapped[int] = mapped_column(primary_key=True)
    # 판정 하나에 피드백은 하나만 (unique)
    decision_id: Mapped[int] = mapped_column(ForeignKey(f"{SCHEMA}.decisions.id"), unique=True)
    action: Mapped[str] = mapped_column(String(20))  # template_1 | template_2 | llm | edited | reject
    final_text: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class EventRow(Base):
    """처리 이력 로그 한 줄 (로그 탭)."""

    __tablename__ = "events"
    __table_args__ = {"schema": SCHEMA}

    id: Mapped[int] = mapped_column(primary_key=True)
    type: Mapped[str] = mapped_column(String(20), index=True)
    message: Mapped[str] = mapped_column(Text)
    conversation_id: Mapped[int | None] = mapped_column(Integer)
    decision_id: Mapped[int | None] = mapped_column(Integer)
    data: Mapped[dict] = mapped_column(JsonType)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


def make_engine(url: str | URL) -> Engine:
    if str(url).startswith("sqlite"):
        # 테스트용 SQLite: 스키마가 없으므로 app 스키마를 지우고, 메모리 DB를 모든 요청이 같이 쓰게 한다
        return create_engine(
            url,
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
            execution_options={"schema_translate_map": {SCHEMA: None}},
        )
    # pool_pre_ping: DB를 다시 켠 뒤에도 끊긴 연결을 쓰지 않게 한다
    return create_engine(url, pool_pre_ping=True)


def init_db(engine: Engine) -> None:
    """app 스키마와 테이블을 만든다 (이미 있으면 그대로 둔다)."""
    try:
        with engine.begin() as conn:
            if engine.dialect.name == "postgresql":
                conn.execute(text(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}"))
            Base.metadata.create_all(conn)
    except OperationalError as e:
        raise RuntimeError(
            "PostgreSQL에 연결할 수 없습니다. Windows 터미널에서 저장소 루트로 가서 "
            "`docker compose up -d postgres`로 DB를 먼저 켜고, .env의 POSTGRES_* 값을 확인하세요."
        ) from e


def reset_db(engine: Engine) -> None:
    """테이블을 모두 지우고 다시 만든다 (테스트용)."""
    Base.metadata.drop_all(engine)
    init_db(engine)


def is_db_ready(engine: Engine) -> bool:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except OperationalError:
        return False
