"""고객 화면(/chat)용 API: /api/public/...

사장님 API(/api/...)와 나눠 둔다. 배포할 때 nginx는 /api/public/만 비밀번호 없이 열고, 나머지 /api/는 잠근다.
응답에는 판정 정보(적중 확률·판정 이유·비용 등)를 넣지 않는다. 고객은 메시지만 본다.

대화 토큰: 고객이 대화 번호만 바꿔서 남의 대화를 보지 못하게, 대화를 시작할 때 서명된 토큰을 준다.
토큰 = HMAC(비밀 키, 대화 번호)라서 DB에 저장하지 않는다. 화면은 X-Chat-Token 헤더로 보내고,
실시간 연결(EventSource)은 헤더를 붙일 수 없어서 ?token=으로 보낸다.
"""

import hashlib
import hmac
from datetime import datetime

from fastapi import APIRouter, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from .events import SSE_HEADERS, event_stream
from .llm import LLMError
from .pipeline import respond_to_customer
from .profiles import demo_categories, get_suggestions, load_profiles

router = APIRouter(prefix="/api/public", tags=["고객 화면"])


class ShopOut(BaseModel):
    category: str  # 대화를 시작할 때 보내는 값
    name: str  # A식당, C카페 …
    business_hours: str | None
    suggestions: list[str] = []  # 가게를 고르면 보여주는 추천 질문 (shop_catalogs.json)


class PublicConversationIn(BaseModel):
    category: str = Field(min_length=1)
    customer_name: str | None = Field(default=None, max_length=50)


class PublicConversationOut(BaseModel):
    conversation_id: int
    token: str
    shop: ShopOut


class PublicMessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


class PublicMessage(BaseModel):
    id: int
    role: str  # customer(고객) | bot(자동 답장) | owner(사장님)
    text: str
    created_at: datetime


class PublicSendOut(BaseModel):
    message: PublicMessage  # 고객이 보낸 메시지
    reply: PublicMessage | None  # 자동 답장 (꺼져 있으면 None, 사장님 답장은 실시간으로 온다)


def make_token(secret: str, conversation_id: int) -> str:
    return hmac.new(secret.encode(), f"conversation:{conversation_id}".encode(), hashlib.sha256).hexdigest()[:32]


def _shops() -> dict[str, dict]:
    """업종 → 가게 (가게 이름 순: A식당, C카페, …). 시연 가게(메뉴 표가 있는 5곳)만.

    업종 14개는 ML 데이터·모델의 값이라 백엔드·사장님 화면에는 그대로 두고, 고객 화면에만 줄인다 (2026-10-13).
    """
    profiles = load_profiles()
    shops = {
        category: {
            "category": category,
            "name": p["shop"]["name"],
            "business_hours": p["shop"].get("business_hours"),
            "suggestions": get_suggestions(category),
        }
        for category, p in profiles.items()
        if category in demo_categories()
    }
    return dict(sorted(shops.items(), key=lambda item: item[1]["name"]))


def _check_token(request: Request, conversation_id: int, token: str | None):
    """토큰이 맞으면 대화를 돌려준다. 토큰이 없거나 틀리면 401, 대화가 없으면 404."""
    expected = make_token(request.app.state.token_secret, conversation_id)
    if not token or not hmac.compare_digest(token, expected):
        raise HTTPException(status_code=401, detail="대화 토큰이 없거나 맞지 않습니다")
    conversation = request.app.state.store.get_conversation(conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="대화를 찾을 수 없습니다")
    return conversation


@router.get("/shops", response_model=list[ShopOut])
def list_shops() -> list[dict]:
    return list(_shops().values())


@router.post("/conversations", response_model=PublicConversationOut)
def start_conversation(request: Request, body: PublicConversationIn) -> dict:
    """가게를 골라 대화 시작. 자동 답장이 켜진 상태로 시작한다 (사장님이 화면에서 끌 수 있다)."""
    shop = _shops().get(body.category)
    if shop is None:
        raise HTTPException(status_code=422, detail=f"없는 가게(업종)입니다: {body.category}")
    store = request.app.state.store
    name = body.customer_name.strip() if body.customer_name and body.customer_name.strip() else None
    conversation = store.create(body.category, name, auto_reply=True)
    store.add_event(
        "conversation",
        f"대화 {conversation.id} 생성 (고객 화면) · {conversation.customer_name} · {shop['name']}",
        conversation_id=conversation.id,
    )
    return {
        "conversation_id": conversation.id,
        "token": make_token(request.app.state.token_secret, conversation.id),
        "shop": shop,
    }


@router.get("/conversations/{conversation_id}/messages", response_model=list[PublicMessage])
def list_messages(
    request: Request,
    conversation_id: int,
    after: int = Query(default=0, ge=0),  # 이 번호보다 뒤의 메시지만 (다시 연결됐을 때 놓친 것)
    x_chat_token: str | None = Header(default=None),
    token: str | None = None,
) -> list[dict]:
    _check_token(request, conversation_id, x_chat_token or token)
    return request.app.state.store.messages_after(conversation_id, after)


@router.post("/conversations/{conversation_id}/messages", response_model=PublicSendOut)
def send_message(
    request: Request, conversation_id: int, body: PublicMessageIn, x_chat_token: str | None = Header(default=None)
) -> dict:
    """고객 메시지 → 판정 → (자동 답장이 켜져 있으면) 답장. 답장은 응답과 실시간 연결 모두로 간다."""
    state = request.app.state
    conversation = _check_token(request, conversation_id, x_chat_token)
    text = body.text.strip()
    if not text:
        raise HTTPException(status_code=422, detail="메시지가 비어 있습니다")
    verifier = state.models.verifier
    if verifier is None:
        raise HTTPException(status_code=503, detail="잠시 후 다시 시도해 주세요")
    try:
        decision, auto_reply = respond_to_customer(
            conversation, text, conversation.category, state.default_threshold(verifier),
            state.store, verifier, state.llm, budget_krw=state.settings.llm_daily_budget_krw,
        )
    except LLMError as e:
        state.store.add_event("error", f"답장 생성 실패 (고객 화면): {e}", conversation_id=conversation_id)
        raise HTTPException(status_code=502, detail="답장을 만들지 못했습니다. 잠시 후 다시 시도해 주세요") from e
    messages = {m["id"]: m for m in state.store.messages_after(conversation_id, decision.message_id - 1)}
    return {
        "message": messages[decision.message_id],
        "reply": messages.get(auto_reply["message_id"]) if auto_reply else None,
    }


@router.get("/conversations/{conversation_id}/stream")
async def stream(request: Request, conversation_id: int, token: str | None = None):
    """실시간 연결 (SSE). 이벤트: message(새 메시지), typing({active}: 답장 작성 중)."""
    # 토큰 확인은 DB를 읽으므로 스레드에서 (이벤트 루프를 막지 않게)
    await run_in_threadpool(_check_token, request, conversation_id, token)
    return StreamingResponse(
        event_stream(request.app.state.hub, request, conversation_id),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )
