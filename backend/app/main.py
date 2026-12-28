import secrets
from datetime import datetime
from typing import Literal

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from . import public
from .accounts import seed_demo_accounts
from .db import init_db, is_db_ready, make_engine
from .events import SSE_HEADERS, EventHub, event_stream
from .llm import LLMError, get_llm
from .model_manager import ModelManager, ReloadBusyError
from .pipeline import decision_response, regenerate, respond_to_customer
from .settings import Settings, get_settings
from .store import ConversationStore, FeedbackExistsError
from .verifier import DATA_DIR, get_verifier, model_source, read_csv

# 업종 14개 (AI-Hub 「소상공인 고객 주문 질의-응답」의 category 값과 글자까지 같아야 한다)
CATEGORIES = [
    "가구인테리어", "건강", "기타", "디지털가전", "병원", "뷰티", "생활잡화",
    "슈퍼", "식품", "음식점", "의류", "출산육아", "카페", "패션",
]


class ConversationIn(BaseModel):
    category: str | None = None
    customer_name: str | None = Field(default=None, max_length=50)  # 없으면 "고객 N" (N은 순번, store.create)
    auto_reply: bool = True  # 자동 답장 (끄면 지금까지처럼 추천만 만들고 사장님이 고른다)


class ConversationPatch(BaseModel):
    auto_reply: bool


class MessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    category: str = Field(min_length=1)
    threshold: float | None = Field(default=None, ge=0, le=1)


class OwnerMessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


class Suggestion(BaseModel):
    text: str
    slots: list[str]


class AutoReplyOut(BaseModel):
    message_id: int
    text: str  # 고객에게 보낸 문장 (빈칸을 모두 채운 것)


class MessageOut(BaseModel):
    decision_id: int
    hit: bool
    source: str  # "cache" | "llm" | "fallback"(하루 LLM 비용 한도를 넘어 기본 안내 답장)
    suggestions: list[Suggestion]
    similarity: float | None
    hit_prob: float | None
    cluster: dict | None
    threshold: float
    skipped_by_filter: bool
    reason: str | None  # 판정 이유 (pipeline.REASONS)
    llm_model: str | None
    input_tokens: int
    output_tokens: int
    cost_krw: float
    latency_ms: int
    auto_reply: AutoReplyOut | None = None  # 자동 답장으로 바로 보낸 경우 (꺼져 있으면 None, 추천만 만든다)


class MessageItem(BaseModel):
    id: int
    role: str  # customer | owner(사장님) | bot(자동 답장)
    text: str
    created_at: datetime


class ConversationSummaryOut(BaseModel):
    conversation_id: int
    customer_name: str
    category: str | None
    created_at: datetime
    updated_at: datetime
    last_message: MessageItem | None
    waiting: bool  # 마지막 메시지가 고객 메시지 (사장님 답장 대기)
    inquiry_type: Literal["delivery", "refund", "purchase", "question"] | None  # 최근 고객 메시지의 문의 구분 (inquiry.py)
    auto_reply: bool  # 자동 답장 켜짐
    customer_email: str | None = None  # 회원(고객 화면에서 로그인)의 이메일. null이면 게스트 (2026-10-14)


class ConversationDetailOut(BaseModel):
    conversation_id: int
    customer_name: str
    category: str | None
    created_at: datetime
    auto_reply: bool
    messages: list[MessageItem]
    pending: MessageOut | None  # 아직 처리하지 않은 답장 추천 (고객을 다시 골랐을 때 추천 카드에 보여준다)


# 사장님 버튼으로 보내는 처리 종류. auto(자동 답장)는 서버만 기록한다
FeedbackAction = Literal["template_1", "template_2", "llm", "edited", "reject"]
RecordedAction = Literal["template_1", "template_2", "llm", "edited", "reject", "auto"]

FEEDBACK_LABELS = {
    "template_1": "캐시 답장 1 사용",
    "template_2": "캐시 답장 2 사용",
    "llm": "AI 답장 사용",
    "edited": "수정 후 사용",
    "reject": "거절",
}

EventType = Literal["conversation", "message", "decision", "llm_call", "regenerate", "feedback", "model_reload", "error"]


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
    reason: str | None  # 판정 이유 (pipeline.REASONS). 이전 기록은 None
    cost_krw: float
    latency_ms: int
    llm_model: str | None
    regenerated_from: int | None
    feedback: RecordedAction | None


class EventOut(BaseModel):
    id: int
    created_at: datetime
    type: EventType
    message: str
    conversation_id: int | None
    decision_id: int | None
    data: dict


class SimulationRow(BaseModel):
    threshold: float
    hit_rate: float  # 처리 비율: 전체 문의 중 캐시로 추천한 비율
    accuracy: float  # 정밀도: 추천한 것 중 맞은 비율
    correct_per_100: float  # 100건당 맞는 캐시 추천
    wrong_per_100: float  # 100건당 틀린 캐시 추천
    llm_per_100: float  # 100건당 LLM 호출 (미적중)


class SimulationOut(BaseModel):
    source: str  # "mock"(임시 데이터) | "model"(지금 쓰는 모델의 전달 폴더)
    model_version: str | None  # 곡선을 가져온 모델 (임시 데이터면 None)
    evaluated_on: str | None  # 곡선을 잰 자료 (예: historical_validation_GPU_FP16)
    default_threshold: float  # 지금 서버의 기본 기준값 (0.01 간격 격자에 없을 수 있다)
    rows: list[SimulationRow]


class ExampleOut(BaseModel):
    category: str
    text: str
    expected: Literal["hit", "miss"]  # 지금 판정기 기준 예상 결과 (실제 모델이면 그 모델, mock이면 가짜 판정기)


def _read_csv(name: str) -> list[dict]:
    return read_csv(DATA_DIR / name)


class ReloadIn(BaseModel):
    # MLflow 등록 모델 shi-semantic-cache의 버전. 생략하면 기본 모델 (@champion). 롤백은 @previous의 버전을 넣는다
    version: str | None = Field(default=None, min_length=1, max_length=64)


class StatsOut(BaseModel):
    messages: int
    cache_hits: int
    llm_calls: int
    regenerations: int
    skipped_by_filter: int
    feedback: int
    total_cost_krw: float
    avg_llm_cost_krw: float | None
    # 절감 추정 (LLM 호출 평균 비용 기준). LLM 호출이 아직 없으면 None
    savings_rate: float | None  # 추정 절감액 ÷ 캐시 없었을 때 비용 (0~1)
    estimated_cost_without_cache_krw: float | None  # 실제 비용 + 추정 절감액
    estimated_savings_krw: float | None  # 캐시 적중 수 × LLM 호출 평균 비용
    today_llm_cost_krw: float  # 오늘(한국 시간 0시부터) LLM 비용
    daily_budget_krw: float  # 하루 LLM 비용 한도 (0이면 한도 없음)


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
    if action == "llm" and decision.source not in ("llm", "fallback"):  # 기본 안내 답장도 "AI 답장 사용"으로 기록
        return "이 판정은 AI 생성 답장이 아닙니다"
    return None


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(title="semcache backend")
    app.state.settings = settings
    source = model_source(settings)  # 잘못된 MODEL_SOURCE는 서버 시작 때 바로 알린다
    app.state.models = ModelManager(lambda version: get_verifier(settings, version))
    # 실제 모델(local/mlflow)은 로딩이 약 25초 걸려서 따로 읽는다. 그동안 /readyz는 503. none/mock은 바로 끝난다
    app.state.models.load_initial(background=source in ("local", "mlflow"))
    app.state.llm = get_llm(settings)
    app.state.engine = make_engine(settings.db_url)
    init_db(app.state.engine)
    app.state.hub = EventHub()  # 실시간 이벤트 (events.py)
    app.state.store = ConversationStore(app.state.engine, hub=app.state.hub)
    # 고객 화면 대화 토큰의 비밀 키 (public.py). 설정이 없으면 이번 실행에서만 쓰는 값
    app.state.token_secret = settings.public_token_secret or secrets.token_hex(32)
    if settings.seed_demo_accounts:  # 시연 고객 계정 (없는 이메일만, accounts.py)
        for email in seed_demo_accounts(app.state.store):
            app.state.store.add_event("conversation", f"시연 고객 계정 추가: {email} (지난 대화 포함)")

    def default_threshold(verifier=None) -> float:
        """기본 기준값: 실제 모델이면 그 모델의 thresholds.json, 아니면 .env의 DEFAULT_THRESHOLD."""
        verifier = verifier or app.state.models.verifier
        value = getattr(verifier, "default_threshold", None)
        return value if value is not None else settings.default_threshold

    app.state.default_threshold = default_threshold
    app.include_router(public.router)  # 고객 화면 API (/api/public/...)

    def get_decision_or_404(decision_id: int):
        decision = app.state.store.get_decision(decision_id)
        if decision is None:
            raise HTTPException(status_code=404, detail="판정을 찾을 수 없습니다")
        return decision

    def log_error(message: str, **ids) -> None:
        app.state.store.add_event("error", message, **ids)

    @app.post("/api/conversations")
    def create_conversation(body: ConversationIn | None = None) -> dict:
        body = body or ConversationIn()
        name = body.customer_name.strip() if body.customer_name else None
        conversation = app.state.store.create(body.category, name, auto_reply=body.auto_reply)
        app.state.store.add_event(
            "conversation",
            f"대화 {conversation.id} 생성 · {conversation.customer_name} · {conversation.category or '업종 없음'}",
            conversation_id=conversation.id,
        )
        return {"conversation_id": conversation.id, "customer_name": conversation.customer_name}

    @app.get("/api/conversations", response_model=list[ConversationSummaryOut])
    def list_conversations(limit: int = Query(default=100, ge=1, le=500)) -> list[dict]:
        """고객 목록 (최근에 메시지가 오간 대화부터)."""
        return [
            {
                "conversation_id": c.id,
                "customer_name": c.customer_name,
                "category": c.category,
                "created_at": c.created_at,
                "updated_at": c.updated_at,
                "last_message": c.last_message,
                "waiting": c.waiting,
                "inquiry_type": c.inquiry_type,
                "auto_reply": c.auto_reply,
                "customer_email": c.customer_email,
            }
            for c in app.state.store.list_conversations(limit)
        ]

    @app.patch("/api/conversations/{conversation_id}")
    def patch_conversation(conversation_id: int, body: ConversationPatch) -> dict:
        """자동 답장 켜기·끄기 (사장님 화면의 "자동 답장" 버튼)."""
        conversation = app.state.store.set_auto_reply(conversation_id, body.auto_reply)
        if conversation is None:
            raise HTTPException(status_code=404, detail="대화를 찾을 수 없습니다")
        app.state.store.add_event(
            "conversation",
            f"{conversation.customer_name} 자동 답장 {'켬' if body.auto_reply else '끔'}",
            conversation_id=conversation_id,
            auto_reply=body.auto_reply,
        )
        return {"conversation_id": conversation_id, "auto_reply": conversation.auto_reply}

    @app.post("/api/conversations/{conversation_id}/owner-messages", response_model=MessageItem)
    def post_owner_message(conversation_id: int, body: OwnerMessageIn) -> dict:
        """사장님 직접 메시지. 자동 답장이 켜져 있어도 언제든 보낼 수 있다."""
        store = app.state.store
        if not store.exists(conversation_id):
            raise HTTPException(status_code=404, detail="대화를 찾을 수 없습니다")
        text = body.text.strip()
        if not text:
            raise HTTPException(status_code=422, detail="메시지가 비어 있습니다")
        message_id = store.add_message(conversation_id, "owner", text)
        store.add_event("message", f'사장님: "{text}"', conversation_id=conversation_id)
        return next(m for m in store.all_messages(conversation_id) if m["id"] == message_id)

    @app.get("/api/conversations/{conversation_id}", response_model=ConversationDetailOut)
    def get_conversation(conversation_id: int) -> dict:
        """대화 하나: 메시지 전체와 아직 처리하지 않은 답장 추천."""
        store = app.state.store
        conversation = store.get_conversation(conversation_id)
        if conversation is None:
            raise HTTPException(status_code=404, detail="대화를 찾을 수 없습니다")
        pending = store.pending_decision(conversation_id)
        return {
            "conversation_id": conversation.id,
            "customer_name": conversation.customer_name,
            "category": conversation.category,
            "created_at": conversation.created_at,
            "auto_reply": conversation.auto_reply,
            "messages": store.all_messages(conversation_id),
            "pending": decision_response(pending) if pending else None,
        }

    @app.post("/api/conversations/{conversation_id}/messages", response_model=MessageOut)
    def post_message(conversation_id: int, body: MessageIn) -> dict:
        """고객 메시지 → 판정. 대화의 자동 답장이 켜져 있으면 첫 번째 답장을 바로 보낸다 (응답의 auto_reply)."""
        conversation = app.state.store.get_conversation(conversation_id)
        if conversation is None:
            raise HTTPException(status_code=404, detail="대화를 찾을 수 없습니다")
        verifier = app.state.models.verifier  # 이 요청은 끝날 때까지 이 판정기를 쓴다 (도중에 교체돼도 영향 없음)
        if verifier is None:
            raise HTTPException(status_code=503, detail="판정 모델을 아직 불러오지 못했습니다")
        threshold = body.threshold if body.threshold is not None else default_threshold(verifier)
        try:
            decision, auto_reply = respond_to_customer(
                conversation, body.text, body.category, threshold,
                app.state.store, verifier, app.state.llm, budget_krw=settings.llm_daily_budget_krw,
            )
        except LLMError as e:
            log_error(f"답장 생성 실패: {e}", conversation_id=conversation_id)
            raise HTTPException(status_code=502, detail=str(e)) from e
        return {**decision_response(decision), "auto_reply": auto_reply}

    @app.post("/api/decisions/{decision_id}/regenerate", response_model=MessageOut)
    def regenerate_decision(decision_id: int) -> dict:
        """'다른 답장(AI)': 같은 고객 메시지로 LLM 답장을 다시 만든다. 새 decision_id가 붙는다."""
        original = get_decision_or_404(decision_id)
        try:
            decision = regenerate(original, app.state.store, app.state.llm, budget_krw=settings.llm_daily_budget_krw)
        except LLMError as e:
            log_error(f"다른 답장 생성 실패: {e}", conversation_id=original.conversation_id, decision_id=decision_id)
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
        summary = FEEDBACK_LABELS[body.action] + (f' · "{body.final_text.strip()}"' if body.action != "reject" else "")
        app.state.store.add_event(
            "feedback", summary, conversation_id=decision.conversation_id, decision_id=decision_id, action=body.action
        )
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
                "reason": d.reason,
                "cost_krw": d.cost_krw,
                "latency_ms": d.latency_ms,
                "llm_model": d.llm_model,
                "regenerated_from": d.regenerated_from,
                "feedback": (f.action if (f := store.get_feedback(d.id)) else None),
            }
            for d in store.list_decisions(limit)
        ]

    @app.get("/api/logs", response_model=list[EventOut])
    def list_logs(
        limit: int = Query(default=100, ge=1, le=1000),
        type: EventType | None = None,
    ) -> list[dict]:
        """처리 이력 로그 (최근 것부터). type으로 한 종류만 볼 수 있다."""
        return [
            {
                "id": e.id,
                "created_at": e.created_at,
                "type": e.type,
                "message": e.message,
                "conversation_id": e.conversation_id,
                "decision_id": e.decision_id,
                "data": e.data,
            }
            for e in app.state.store.list_events(limit, type)
        ]

    @app.get("/api/events")
    async def owner_events(request: Request):
        """사장님 화면 실시간 연결 (SSE). 모든 대화의 이벤트:
        message(새 메시지), typing({active}), decision(새 답장 추천), conversation({change: created | auto_reply})."""
        return StreamingResponse(event_stream(app.state.hub, request), media_type="text/event-stream", headers=SSE_HEADERS)

    @app.get("/api/stats", response_model=StatsOut)
    def stats() -> dict:
        return {**app.state.store.stats(), "daily_budget_krw": settings.llm_daily_budget_krw}

    @app.get("/api/simulation", response_model=SimulationOut)
    def simulation() -> dict:
        """기준값별 처리 비율·정밀도 곡선 (시뮬레이션 화면용). 실제 모델이면 그 모델의 곡선, 아니면 임시 곡선."""
        verifier = app.state.models.verifier
        curve = getattr(verifier, "curve", None)
        if curve is None:
            return {"source": "mock", "model_version": None, "evaluated_on": None,
                    "default_threshold": default_threshold(verifier), "rows": _read_csv("mock_simulation.csv")}
        return {"source": "model", "model_version": verifier.model_version, "evaluated_on": curve["evaluated_on"],
                "default_threshold": default_threshold(verifier), "rows": curve["rows"]}

    @app.get("/api/examples", response_model=list[ExampleOut])
    def examples(category: str | None = None) -> list[dict]:
        """예시 문의 (채팅 화면 예시 버튼용). category를 주면 그 업종만."""
        if category is not None and category not in CATEGORIES:
            raise HTTPException(status_code=422, detail=f"없는 업종입니다: {category}")
        # 실제 모델이면 그 모델의 예시(전달 폴더), 아니면 가짜 판정기 기준 임시 예시
        rows = getattr(app.state.models.verifier, "examples", None)
        if rows is None:
            rows = _read_csv("mock_examples.csv")
        return [r for r in rows if category is None or r["category"] == category]

    @app.get("/api/categories")
    def categories() -> list[str]:
        return CATEGORIES

    @app.get("/api/model")
    def model_info() -> dict:
        models = app.state.models
        verifier = models.verifier  # 아직 로딩 중이면 None
        return {
            "status": models.status,  # loading | failed | ready | reloading
            "verifier": verifier.name if verifier else source,
            "model_name": verifier.model_name if verifier else None,
            "model_version": verifier.model_version if verifier else None,
            "bundle_version": verifier.bundle_version if verifier else None,
            "embedding_revision": verifier.embedding_revision if verifier else None,
            "core_version": verifier.core_version if verifier else None,
            "loaded_at": models.loaded_at.isoformat() if models.loaded_at else None,
            # 설정 화면의 "기본값": 실제 모델이면 그 모델의 thresholds.json 값
            "default_threshold": default_threshold(),
            "llm_provider": app.state.llm.provider,
            "llm_model": app.state.llm.model,
        }

    @app.post("/admin/reload")
    def reload_model(body: ReloadIn | None = None, authorization: str | None = Header(default=None)):
        """모델 교체 (파이프라인 담당이 curl·스크립트로 부른다). 프론트엔드 프록시는 /api만 넘기므로 화면에서는 부를 수 없다.

        새 모델을 다 읽은 뒤에 바꿔 끼우고, 끝날 때까지 기다렸다가 결과를 돌려준다.
        """
        token = settings.model_admin_token
        # 토큰을 설정하지 않았으면 아무도 교체할 수 없다. 비교는 compare_digest로 (글자별 응답 시간 차이로 토큰을 알아내지 못하게)
        if not token or not secrets.compare_digest((authorization or "").encode(), f"Bearer {token}".encode()):
            return JSONResponse(status_code=401, content={"status": "unauthorized"})
        try:
            result = app.state.models.reload(body.version if body else None)
        except ReloadBusyError:
            return JSONResponse(status_code=409, content={"status": "busy", "reason": "이미 모델을 교체하는 중입니다"})
        if not result.ok:
            app.state.store.add_event("error", f"모델 교체 실패: {result.reason}")
            return JSONResponse(
                status_code=422,
                content={"status": "failed", "reason": result.reason, "model_version": result.model_version},
            )
        app.state.store.add_event(
            "model_reload", f"모델 교체: {result.previous_version} → {result.model_version}",
        )
        return {
            "status": "reloaded",
            "model_version": result.model_version,
            "previous_version": result.previous_version,
            "load_seconds": result.load_seconds,
        }

    @app.get("/healthz")
    def healthz() -> dict:
        return {"status": "ok"}

    @app.get("/readyz")
    def readyz():
        if not is_db_ready(app.state.engine):
            return JSONResponse(status_code=503, content={"status": "not ready", "reason": "DB 연결 안 됨"})
        models = app.state.models
        if not models.ready:  # 처음 시작해서 모델이 없을 때만 503. 교체 중에는 기존 모델로 서비스하므로 200
            reason = f"모델 로딩 실패: {models.error}" if models.error else "모델 로딩 중"
            return JSONResponse(status_code=503, content={"status": "not ready", "reason": reason})
        return {"status": "ready"}

    return app


app = create_app()
