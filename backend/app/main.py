from datetime import datetime
from typing import Literal

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

from .llm import LLMError, get_llm
from .pipeline import decision_response, handle_message, regenerate
from .settings import Settings, get_settings
from .store import ConversationStore, FeedbackExistsError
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
    decision_id: int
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


FeedbackAction = Literal["template_1", "template_2", "llm", "edited", "reject"]


class FeedbackIn(BaseModel):
    action: FeedbackAction
    final_text: str | None = Field(default=None, max_length=1000)


class FeedbackOut(BaseModel):
    feedback_id: int
    decision_id: int
    action: FeedbackAction


class DecisionSummary(BaseModel):
    decision_id: int
    conversation_id: int
    created_at: datetime
    text: str
    source: str
    hit: bool
    similarity: float | None
    hit_prob: float | None
    skipped_by_filter: bool
    cost_krw: float
    latency_ms: int
    llm_model: str | None
    regenerated_from: int | None
    feedback: FeedbackAction | None


class StatsOut(BaseModel):
    messages: int
    cache_hits: int
    llm_calls: int
    regenerations: int
    skipped_by_filter: int
    feedback: int
    total_cost_krw: float
    avg_llm_cost_krw: float | None
    # 아직 계산하지 않는 값 (CLAUDE.md "임시 구현" 참고)
    savings_rate: float | None = None
    estimated_cost_without_cache_krw: float | None = None
    estimated_savings_krw: float | None = None


def _check_feedback(action: str, final_text: str | None, decision) -> str | None:
    """버튼 종류와 판정이 맞는지 확인하고, 맞지 않으면 이유를 돌려준다."""
    if action == "reject":
        return None
    if not final_text or not final_text.strip():
        return "답장을 사용할 때는 final_text가 필요합니다"
    if action.startswith("template_"):
        index = int(action.removeprefix("template_"))
        if decision.source != "cache" or index > len(decision.suggestions):
            return f"이 판정에는 캐시 답장 {index}번이 없습니다"
    if action == "llm" and decision.source != "llm":
        return "이 판정은 AI 생성 답장이 아닙니다"
    return None


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(title="semcache backend")
    app.state.settings = settings
    app.state.verifier = get_verifier(settings)
    app.state.llm = get_llm(settings)
    app.state.store = ConversationStore()  # TODO(DB 단계): PostgreSQL 저장소로 교체

    def get_decision_or_404(decision_id: int):
        decision = app.state.store.get_decision(decision_id)
        if decision is None:
            raise HTTPException(status_code=404, detail="판정을 찾을 수 없습니다")
        return decision

    @app.post("/api/conversations")
    def create_conversation(body: ConversationIn | None = None) -> dict:
        return {"conversation_id": app.state.store.create(body.category if body else None)}

    @app.post("/api/conversations/{conversation_id}/messages", response_model=MessageOut)
    def post_message(conversation_id: int, body: MessageIn) -> dict:
        if not app.state.store.exists(conversation_id):
            raise HTTPException(status_code=404, detail="대화를 찾을 수 없습니다")
        threshold = body.threshold if body.threshold is not None else settings.default_threshold
        try:
            decision = handle_message(
                conversation_id, body.text, body.category, threshold,
                app.state.store, app.state.verifier, app.state.llm,
            )
        except LLMError as e:
            raise HTTPException(status_code=502, detail=str(e)) from e
        return decision_response(decision)

    @app.post("/api/decisions/{decision_id}/regenerate", response_model=MessageOut)
    def regenerate_decision(decision_id: int) -> dict:
        """'다른 답장(AI)': 같은 고객 메시지로 LLM 답장을 다시 만든다. 새 decision_id가 붙는다."""
        original = get_decision_or_404(decision_id)
        try:
            decision = regenerate(original, app.state.store, app.state.llm)
        except LLMError as e:
            raise HTTPException(status_code=502, detail=str(e)) from e
        return decision_response(decision)

    @app.post("/api/decisions/{decision_id}/feedback", response_model=FeedbackOut)
    def post_feedback(decision_id: int, body: FeedbackIn) -> dict:
        decision = get_decision_or_404(decision_id)
        if problem := _check_feedback(body.action, body.final_text, decision):
            raise HTTPException(status_code=422, detail=problem)
        try:
            feedback = app.state.store.add_feedback(decision_id, body.action, body.final_text)
        except FeedbackExistsError as e:
            raise HTTPException(status_code=409, detail="이미 처리한 추천입니다") from e
        # 사장님이 보낸 답장을 대화 기록에 넣어, 다음 메시지에서 LLM이 맥락을 보게 한다
        if body.action != "reject":
            app.state.store.add_message(decision.conversation_id, "owner", body.final_text.strip())
        return {"feedback_id": feedback.id, "decision_id": decision_id, "action": feedback.action}

    @app.get("/api/decisions", response_model=list[DecisionSummary])
    def list_decisions(limit: int = Query(default=20, ge=1, le=200)) -> list[dict]:
        store = app.state.store
        return [
            {
                "decision_id": d.id,
                "conversation_id": d.conversation_id,
                "created_at": d.created_at,
                "text": d.text,
                "source": d.source,
                "hit": d.hit,
                "similarity": d.similarity,
                "hit_prob": d.hit_prob,
                "skipped_by_filter": d.skipped_by_filter,
                "cost_krw": d.cost_krw,
                "latency_ms": d.latency_ms,
                "llm_model": d.llm_model,
                "regenerated_from": d.regenerated_from,
                "feedback": (f.action if (f := store.get_feedback(d.id)) else None),
            }
            for d in store.list_decisions(limit)
        ]

    @app.get("/api/stats", response_model=StatsOut)
    def stats() -> dict:
        return app.state.store.stats()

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
