from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .llm import LLMError, get_llm
from .pipeline import handle_message
from .settings import Settings, get_settings
from .store import ConversationStore
from .verifier import get_verifier

# 업종 목록(목업). TODO(ML팀 연결): ML 팀원의 업종 14개 이름과 맞추기
CATEGORIES = [
    "음식점", "카페·디저트", "베이커리", "꽃집", "의류·잡화", "미용·네일", "반려동물",
    "가구·인테리어", "학원·과외", "사진·스튜디오", "공예·핸드메이드", "숙박·펜션", "운동·필라테스", "수리·세탁",
]


class ConversationIn(BaseModel):
    category: str | None = None


class MessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    category: str = Field(min_length=1)
    threshold: float | None = Field(default=None, ge=0, le=1)


class Suggestion(BaseModel):
    text: str
    slots: list[str]


class MessageOut(BaseModel):
    decision_id: int | None
    hit: bool
    source: str  # "cache" | "llm"
    suggestions: list[Suggestion]
    similarity: float | None
    hit_prob: float | None
    cluster: dict | None
    threshold: float
    skipped_by_filter: bool
    llm_model: str | None
    input_tokens: int
    output_tokens: int
    cost_krw: float
    latency_ms: int


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(title="semcache backend")
    app.state.settings = settings
    app.state.verifier = get_verifier(settings)
    app.state.llm = get_llm(settings)
    app.state.store = ConversationStore()

    @app.post("/api/conversations")
    def create_conversation(body: ConversationIn | None = None) -> dict:
        return {"conversation_id": app.state.store.create(body.category if body else None)}

    @app.post("/api/conversations/{conversation_id}/messages", response_model=MessageOut)
    def post_message(conversation_id: int, body: MessageIn) -> dict:
        if not app.state.store.exists(conversation_id):
            raise HTTPException(status_code=404, detail="대화를 찾을 수 없습니다")
        threshold = body.threshold if body.threshold is not None else settings.default_threshold
        try:
            return handle_message(
                conversation_id, body.text, body.category, threshold,
                app.state.store, app.state.verifier, app.state.llm,
            )
        except LLMError as e:
            raise HTTPException(status_code=502, detail=str(e)) from e

    @app.get("/api/categories")
    def categories() -> list[str]:
        return CATEGORIES

    @app.get("/api/model")
    def model_info() -> dict:
        return {
            "verifier": app.state.verifier.name,
            "model_version": app.state.verifier.model_version,
            "llm_provider": app.state.llm.provider,
            "llm_model": app.state.llm.model,
        }

    @app.get("/healthz")
    def healthz() -> dict:
        return {"status": "ok"}

    @app.get("/readyz")
    def readyz() -> dict:
        # TODO(ML팀 연결): 모델 로딩 전에는 503을 돌려주도록 바꾼다 (B3)
        return {"status": "ready"}

    return app


app = create_app()
